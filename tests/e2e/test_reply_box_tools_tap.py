"""m-25434955: on a phone, the first press on Instagram's «Foto o video», «Archivo», «Nota de
voz», «Mensajes guardados», the heart and «Agregar» works while a field of the reply box has
the focus, with «Qualify te sugiere» open or folded.

Seeded by `chat_fixtures.seed_chats` (`chats_page`). Nothing reaches anyone: «Enviar» is never
pressed, the microphone is a silent stand-in, and each heart stays queued in the test database
(the account is seeded, the channel is in memory and no worker runs).
"""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO

import pytest
from PIL import Image

from .conftest import expect
from .test_reply_box import _instagram, _open
from .test_reply_box_height import _sheet

pytestmark = pytest.mark.e2e

_SIZES = ((375, 553), (360, 740), (390, 844))
_TEXT = "Hola, ¿te lo aparto?"

#: A silent audio track in place of the microphone, counting how often it was asked for.
_FAKE_MICROPHONE = """
(() => {
  window.__micAsked = 0;
  if (!navigator.mediaDevices) return;
  navigator.mediaDevices.getUserMedia = async () => {
    window.__micAsked += 1;
    return new AudioContext().createMediaStreamDestination().stream;
  };
})();
"""


def _press_now(page, button, *, touch: bool) -> None:  # noqa: ANN001
    """One real press at the middle of `button`, where it is now: no wait before it."""
    box = button.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    if touch:
        page.touchscreen.tap(x, y)
    else:
        page.mouse.move(x, y)
        page.mouse.down()
        page.wait_for_timeout(80)
        page.mouse.up()


def _press(page, button, *, touch: bool) -> None:  # noqa: ANN001
    button.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    _press_now(page, button, touch=touch)
    page.wait_for_timeout(800)


def _hearts(page) -> int:  # noqa: ANN001
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(page._qualify_e2e_tenant_id) as session:
        return session.execute(text("SELECT count(*) FROM conversation_outbox")).scalar_one()


def _tool(page, name: str):  # noqa: ANN001, ANN202
    # by CSS, not by role: a lost press leaves the row hidden, and it must still be read
    tools = page.locator(".q-chat-thread .q-reply-tools button")
    if name == "heart":
        return page.locator(".q-chat-thread .q-reply-tools button[aria-label='Enviar un corazón']")
    return tools.filter(has_text=name)


def _file(label: str) -> Callable:
    def check(page, chosen: list, *, touch: bool) -> str:  # noqa: ANN001
        before = len(chosen)
        _press(page, _tool(page, label), touch=touch)
        opened = len(chosen) - before
        return "" if opened == 1 else f"the file chooser opened {opened} times"

    return check


def _voice(page, chosen: list, *, touch: bool) -> str:  # noqa: ANN001
    before = page.evaluate("window.__micAsked")
    _press(page, _tool(page, "Nota de voz"), touch=touch)
    asked = page.evaluate("window.__micAsked") - before
    if asked != 1:
        return f"the microphone was asked for {asked} times"
    recording = page.locator(".q-chat-thread .q-conv-recording")
    expect(recording).to_be_visible()
    recording.get_by_role("button", name="Cancelar").dispatch_event("click")
    expect(recording).to_have_count(0)
    return ""


def _saved(page, chosen: list, *, touch: bool) -> str:  # noqa: ANN001
    library = page.get_by_role("button", name="Editar mensajes guardados")
    _press(page, _tool(page, "Mensajes guardados"), touch=touch)
    if not library.is_visible():
        return "the saved messages did not open"
    assert page.evaluate("!!document.activeElement.closest('[role=dialog]')"), "focus outside"
    page.keyboard.press("Escape")
    expect(library).to_have_count(0)
    return ""


def _heart(page, chosen: list, *, touch: bool) -> str:  # noqa: ANN001
    before = _hearts(page)
    _press(page, _tool(page, "heart"), touch=touch)
    page.wait_for_timeout(1_000)
    queued = _hearts(page) - before
    if queued != 1:
        return f"{queued} hearts were queued"
    expect(_tool(page, "heart")).to_be_enabled()
    return ""


def _buttons_panel(page):  # noqa: ANN001, ANN202
    """«Botones» opened without a press on it (m-25434572 is its own fix)."""
    _tool(page, "Botones").dispatch_event("click")
    new = page.get_by_role("textbox", name="Nuevo botón")
    expect(new).to_be_visible()
    return new


def _add(page, name: str, *, touch: bool | None) -> str:  # noqa: ANN001
    """Types a new button and, with no wait, presses «Agregar» (`touch=None`: Enter)."""
    new = page.get_by_role("textbox", name="Nuevo botón")
    add = page.locator(".q-chat-thread form button[type=submit]", has_text="Agregar")
    chips = page.locator(".q-chat-thread [aria-label='Quitar este botón']")
    add.scroll_into_view_if_needed()
    new.click()
    page.wait_for_timeout(400)
    new.press_sequentially(name)
    if touch is None:
        new.press("Enter")
    else:
        _press_now(page, add, touch=touch)
    page.wait_for_timeout(1_200)
    if chips.count() != 1:
        return f"{chips.count()} buttons added"
    expect(page.locator(".q-chat-thread form")).to_be_visible()
    if not page.locator(".q-chat-thread .q-reply-box").get_by_text(name, exact=True).count():
        return "added with other text than typed"
    expect(new).to_have_value("")
    return ""


def _remove_added(page) -> None:  # noqa: ANN001
    chips = page.locator(".q-chat-thread [aria-label='Quitar este botón']")
    while chips.count():
        left = chips.count()
        chips.first.dispatch_event("click")
        expect(chips).to_have_count(left - 1)


def _agregar(page, chosen: list, *, touch: bool) -> str:  # noqa: ANN001
    new = _buttons_panel(page)
    problem = _add(page, "Quiero pedir", touch=touch)
    _remove_added(page)
    new.fill("")
    _tool(page, "Botones").dispatch_event("click")
    expect(new).to_have_count(0)
    return problem


_CASES: tuple[tuple[str, Callable], ...] = (
    ("Foto o video", _file("Foto o video")),
    ("Archivo", _file("Archivo")),
    ("Nota de voz", _voice),
    ("Mensajes guardados", _saved),
    ("corazón", _heart),
    ("Agregar", _agregar),
)


def _check(page, *, touch: bool) -> None:  # noqa: ANN001
    ids = page._qualify_e2e_chats
    page.add_init_script(_FAKE_MICROPHONE)
    chosen: list = []
    page.on("filechooser", chosen.append)
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    failures: list[str] = []
    for width, height in _SIZES:
        page.set_viewport_size({"width": width, "height": height})
        for open_ in (True, False):
            where = f"{width}x{height}, sheet {'open' if open_ else 'folded'}"
            _open(page, _instagram(ids, "instagram_open"))
            _sheet(page, open_=open_)
            for name, case in _CASES:
                field.click()  # first: with text and no focus, the open sheet hides the tools
                field.fill(_TEXT)
                page.wait_for_timeout(600)
                expect(field).to_be_focused()
                problem = case(page, chosen, touch=touch)
                if problem:
                    failures.append(f"{name} | {where}: {problem}")
                    page.keyboard.press("Escape")
                expect(field).to_have_value(_TEXT)
    assert not failures, "\n".join(failures)


def test_a_press_reaches_each_tool_with_the_keyboard_up(chats_page) -> None:  # noqa: ANN001
    _check(chats_page, touch=False)


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_a_tap_reaches_each_tool_with_the_keyboard_up(chats_page) -> None:  # noqa: ANN001
    _check(chats_page, touch=True)


def test_enter_adds_the_button_and_keeps_the_field(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    page.set_viewport_size({"width": 375, "height": 553})
    _open(page, _instagram(page._qualify_e2e_chats, "instagram_open"))
    new = _buttons_panel(page)
    assert _add(page, "Quiero pedir", touch=None) == ""
    expect(new).to_be_focused()  # the next one is typed straight away
    _remove_added(page)


# --- what keeping the focus changes next: the ✕ of what was attached, the recording row,
# the focus after «Agregar» and where «Mensajes guardados» opens -------------------------

#: Enough saved messages (the account's own defaults come first) to make the list scroll.
_EXTRA_SAVED = 8

#: Where the popover is, against its button and the window, with the button still drawn.
_PLACE = """
(popover) => {
  const trigger = [...document.querySelectorAll('.q-chat-thread .q-reply-tools button')]
    .find((b) => b.textContent.includes('Mensajes guardados'));
  const p = popover.getBoundingClientRect(), t = trigger.getBoundingClientRect();
  return {
    drawn: t.width > 0 && t.height > 0,
    inside: p.top >= -0.5 && p.left >= -0.5 && p.bottom <= innerHeight + 0.5
      && p.right <= innerWidth + 0.5,
    gap: Math.round(Math.max(t.top - p.bottom, p.top - t.bottom)),
    over_button: p.left <= t.right && p.right >= t.left,
    top: Math.round(p.top), bottom: Math.round(p.bottom), vh: innerHeight,
  };
}
"""

#: Scrolled to, the message takes the press at its middle.
_PRESSABLE = """
(item) => {
  item.scrollIntoView({block: 'nearest'});
  const r = item.getBoundingClientRect();
  const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return !!at && item.contains(at);
}
"""


def _png() -> bytes:
    out = BytesIO()
    Image.new("RGB", (64, 64), (200, 80, 40)).save(out, "PNG")
    return out.getvalue()


def _save_messages(page) -> None:  # noqa: ANN001
    from uuid import UUID

    from qualify_api.conversations.composition import production_template_service

    service = production_template_service()
    for number in range(_EXTRA_SAVED):
        service.create(
            tenant_id=page._qualify_e2e_tenant_id,
            connection_id=UUID(page._qualify_e2e_chats["instagram_connection"]),
            title=f"Aviso {number}",
            body="Ya te aviso.",
            user_id=page._qualify_e2e_user_id,
        )


def _each_screen(page):  # noqa: ANN001, ANN202
    """The chat at each size, sheet open and folded, the reply typed and focused."""
    for width, height in _SIZES:
        page.set_viewport_size({"width": width, "height": height})
        for open_ in (True, False):
            _open(page, _instagram(page._qualify_e2e_chats, "instagram_open"))
            _sheet(page, open_=open_)
            field = page.locator(".q-chat-thread .q-reply-row textarea")
            field.click()
            field.fill(_TEXT)
            page.wait_for_timeout(600)
            yield f"{width}x{height}, sheet {'open' if open_ else 'folded'}", field


def _check_rows(page, *, touch: bool) -> None:  # noqa: ANN001
    page.add_init_script(_FAKE_MICROPHONE)
    chip = page.locator(".q-chat-thread .q-conv-attach")
    recording = page.locator(".q-chat-thread .q-conv-recording")
    failures: list[str] = []
    for where, field in _each_screen(page):
        with page.expect_file_chooser() as chooser:
            _press(page, _tool(page, "Foto o video"), touch=touch)
        chooser.value.set_files({"name": "plato.png", "mimeType": "image/png", "buffer": _png()})
        remove = chip.get_by_role("button", name="Quitar el adjunto")
        expect(remove).to_be_visible(timeout=30_000)
        page.wait_for_timeout(600)
        _press(page, remove, touch=touch)
        if chip.count():
            failures.append(f"{where}: «Quitar el adjunto» lost the press")
            remove.dispatch_event("click")
        expect(chip).to_have_count(0)
        for label in ("Cancelar", "Listo"):
            field.click()
            page.wait_for_timeout(600)
            _press(page, _tool(page, "Nota de voz"), touch=touch)
            expect(recording).to_be_visible()
            page.wait_for_timeout(1_000)  # something to have recorded
            button = page.locator(".q-conv-recording button", has_text=label)
            _press(page, button, touch=touch)
            try:
                expect(recording).to_have_count(0, timeout=15_000)
            except AssertionError:
                failures.append(f"{where}: «{label}» lost the press")
                button.dispatch_event("click")
                expect(recording).to_have_count(0, timeout=15_000)
            page.wait_for_timeout(1_000)
            if chip.count():
                chip.get_by_role("button", name="Quitar el adjunto").dispatch_event("click")
                expect(chip).to_have_count(0)
        expect(field).to_have_value(_TEXT)
    assert not failures, "\n".join(failures)


def _check_saved(page, *, touch: bool) -> None:  # noqa: ANN001
    _save_messages(page)
    items = page.locator(".q-conv-template-item")
    failures: list[str] = []
    for where, field in _each_screen(page):
        _press(page, _tool(page, "Mensajes guardados"), touch=touch)
        popover = page.locator(".q-conv-templates")
        expect(items.nth(_EXTRA_SAVED)).to_be_attached()
        page.wait_for_timeout(600)
        place = popover.evaluate(_PLACE)
        if not (place["drawn"] and place["inside"] and place["over_button"] and place["gap"] <= 16):
            failures.append(f"{where}: the list is away from its button or off screen {place}")
        for name, item in (("first", items.first), ("last", items.last)):
            if not item.evaluate(_PRESSABLE):
                failures.append(f"{where}: the {name} saved message cannot be pressed")
        page.keyboard.press("Escape")
        expect(popover).to_have_count(0)
        expect(field).to_have_value(_TEXT)
    assert not failures, "\n".join(failures)


def _check_two_in_a_row(page, *, touch: bool) -> None:  # noqa: ANN001
    page.set_viewport_size({"width": 375, "height": 553})
    _open(page, _instagram(page._qualify_e2e_chats, "instagram_open"))
    new = _buttons_panel(page)
    add = page.locator(".q-chat-thread form button[type=submit]", has_text="Agregar")
    chips = page.locator(".q-chat-thread [aria-label='Quitar este botón']")
    add.scroll_into_view_if_needed()
    new.click()
    page.wait_for_timeout(400)
    for number, name in enumerate(("Quiero pedir", "Ver el menú"), start=1):
        new.press_sequentially(name) if number == 1 else page.keyboard.type(name)
        _press_now(page, add, touch=touch)
        page.wait_for_timeout(1_200)
        expect(chips).to_have_count(number)
        expect(new).to_be_focused()
        expect(new).to_have_value("")
        add.scroll_into_view_if_needed()
    _remove_added(page)


def test_a_press_reaches_the_rows_above_the_text(chats_page) -> None:  # noqa: ANN001
    _check_rows(chats_page, touch=False)


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_a_tap_reaches_the_rows_above_the_text(chats_page) -> None:  # noqa: ANN001
    _check_rows(chats_page, touch=True)


def test_the_saved_messages_open_by_their_button(chats_page) -> None:  # noqa: ANN001
    _check_saved(chats_page, touch=False)


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_the_saved_messages_open_by_their_button_on_touch(chats_page) -> None:  # noqa: ANN001
    _check_saved(chats_page, touch=True)


def test_two_buttons_are_added_in_a_row(chats_page) -> None:  # noqa: ANN001
    _check_two_in_a_row(chats_page, touch=False)


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_two_buttons_are_added_in_a_row_on_touch(chats_page) -> None:  # noqa: ANN001
    _check_two_in_a_row(chats_page, touch=True)


# --- «Cancelar» / «Listo» with the keyboard up in «Nuevo botón» ----------------------------


def _check_recording_from_the_panel(page, *, touch: bool) -> None:  # noqa: ANN001
    page.add_init_script(_FAKE_MICROPHONE)
    chip = page.locator(".q-chat-thread .q-conv-attach")
    recording = page.locator(".q-chat-thread .q-conv-recording")
    failures: list[str] = []
    for width, height in _SIZES:
        page.set_viewport_size({"width": width, "height": height})
        for label in ("Listo", "Cancelar"):
            _open(page, _instagram(page._qualify_e2e_chats, "instagram_open"))
            _sheet(page, open_=True)
            page.locator(".q-chat-thread .q-reply-row textarea").fill(_TEXT)
            new = page.get_by_role("textbox", name="Nuevo botón")
            page.wait_for_timeout(600)
            if not new.count():
                new = _buttons_panel(page)
            new.click()
            page.wait_for_timeout(600)
            _press(page, _tool(page, "Nota de voz"), touch=touch)
            expect(recording).to_be_visible()
            page.wait_for_timeout(1_000)  # something to have recorded
            focus = page.evaluate("document.activeElement.getAttribute('aria-label')")
            button = page.locator(".q-conv-recording button", has_text=label)
            _press(page, button, touch=touch)
            try:
                expect(recording).to_have_count(0, timeout=15_000)
            except AssertionError:
                failures.append(f"{width}x{height}: «{label}» lost the press (focus {focus})")
                button.dispatch_event("click")
                expect(recording).to_have_count(0, timeout=15_000)
            page.wait_for_timeout(1_000)
            if label == "Listo":  # the note is attached, not sent
                expect(chip).to_be_visible(timeout=30_000)
                chip.get_by_role("button", name="Quitar el adjunto").dispatch_event("click")
            expect(chip).to_have_count(0)
    assert not failures, "\n".join(failures)


def test_a_press_ends_a_recording_with_the_keyboard_in_the_panel(chats_page) -> None:  # noqa: ANN001
    _check_recording_from_the_panel(chats_page, touch=False)


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_a_tap_ends_a_recording_with_the_keyboard_in_the_panel(chats_page) -> None:  # noqa: ANN001
    _check_recording_from_the_panel(chats_page, touch=True)


# --- the next name typed before the server answers «Agregar» -------------------------------

#: The state socket's replies arrive `window.__slow` ms late, in order.
_SLOW_SERVER = """
window.__slow = 0;
const own = Object.getOwnPropertyDescriptor(WebSocket.prototype, 'onmessage');
Object.defineProperty(WebSocket.prototype, 'onmessage', {
  configurable: true,
  get() { return own.get.call(this); },
  set(handler) {
    own.set.call(this, handler && ((event) => window.__slow
      ? setTimeout(() => handler.call(this, event), window.__slow)
      : handler.call(this, event)));
  },
});
"""


@pytest.mark.parametrize("how", ["press", "enter"])
def test_the_next_name_does_not_join_the_one_just_added(chats_page, how: str) -> None:  # noqa: ANN001
    page = chats_page
    page.add_init_script(_SLOW_SERVER)
    page.set_viewport_size({"width": 390, "height": 844})
    _open(page, _instagram(page._qualify_e2e_chats, "instagram_open"))
    _sheet(page, open_=False)
    new = _buttons_panel(page)
    add = page.locator(".q-chat-thread form button[type=submit]", has_text="Agregar")
    chips = page.locator(".q-chat-thread [aria-label='Quitar este botón']")
    add.scroll_into_view_if_needed()
    new.click()
    new.press_sequentially("Pedir")
    page.wait_for_timeout(900)
    page.evaluate("window.__slow = 1500")
    add.click() if how == "press" else new.press("Enter")
    page.wait_for_timeout(80)
    page.keyboard.type("Precios", delay=50)
    page.wait_for_timeout(6_000)
    expect(new).to_have_value("Precios")
    expect(chips).to_have_count(1)
    page.evaluate("window.__slow = 0")
    _remove_added(page)
