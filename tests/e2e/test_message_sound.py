"""m-25192045 (épica m-25192035 nivel 1): a sound when a customer writes.

In a browser, on a business with seeded chats (`chats_page`):

1. the chats that existed at load never sound;
2. until the page is touched the browser keeps audio locked and the notice says so;
   «Activar sonido» unlocks it (one tap) and plays the test sound;
3. a customer message arriving later (WhatsApp, then Instagram) sounds once each, on a
   screen that is not the chats; the owner's own reply does not;
4. «Ajustes de chats» › «Sonido de mensajes nuevos» shows the state and silences it.

The sound is counted through `window.__qualifyChimeCount` (set by
`assets/message-sound.js` each time it plays). The «new customer message» is written
straight on the chat row (`threads.last_inbound_at`), as both ingestions do, through
`tenant_session` — no Meta call, no worker. Pictures at 1280 and 375 px when
`QUALIFY_E2E_SHOTS` names a folder.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from qualify_api.whatsapp.menus.repository import MenuNeedsOrderFlow

from .conftest import OBJECTS_DIR, _open_business, expect
from .style_fixtures import give_material, show_photos, visit
from .test_create_required_field import _to_say
from .test_focus_return import _seed_pieces
from .test_menu_order_form_upgrade import _seed as _seed_menu

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
#: The heartbeat is 30 s; leave room for one late beat.
_BEAT_MS = 75_000


def _shot(page, name: str) -> None:  # noqa: ANN001 — a Playwright Page
    if _SHOTS:
        Path(_SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(_SHOTS) / f"{name}.png"), full_page=False)


#: An audio player that never leaves «suspended» (a browser that has not allowed audio).
_LOCKED_AUDIO = """
(() => {
  class LockedAudio {
    constructor() { this.state = "suspended"; this.currentTime = 0; this.destination = {}; }
    resume() { return Promise.resolve(); }
    createBuffer() { return {}; }
    createBufferSource() { return { connect() {}, start() {} }; }
  }
  window.AudioContext = LockedAudio;
  window.webkitAudioContext = LockedAudio;
})();
"""


def _count(page) -> int:  # noqa: ANN001
    return int(page.evaluate("window.__qualifyChimeCount || 0"))


def _bump(
    tenant_id: uuid.UUID, thread_id: str, *, inbound: bool, sent_ago: timedelta = timedelta(0)
) -> None:
    """What an ingestion does when a message arrives: the message row (stored NOW, by the
    database clock) and the chat row's `GREATEST` of the send instants. `sent_ago` makes
    a late arrival (the fallback sync, a backlog)."""
    from qualify_api.inbox.models import Message, Thread
    from qualify_shared.db.session import tenant_session

    sent = datetime.now(UTC) - sent_ago
    with tenant_session(tenant_id) as session:
        thread = session.get(Thread, uuid.UUID(thread_id))
        assert thread is not None
        session.add(
            Message(
                tenant_id=tenant_id,
                thread_id=thread.id,
                connection_id=thread.connection_id,
                external_message_id=f"e2e-sound-{uuid.uuid4().hex[:10]}",
                direction="inbound" if inbound else "outbound",
                text="¿Tienen domicilio?" if inbound else "Sí, hasta las 9",
                posted_at=sent,
                shape_version="e2e-sound",
            )
        )
        thread.last_message_at = max(thread.last_message_at or sent, sent)
        if inbound:
            thread.last_inbound_at = max(thread.last_inbound_at or sent, sent)


def _wait_for_count(page, want: int, timeout_ms: int = _BEAT_MS) -> None:  # noqa: ANN001
    page.wait_for_function(
        "want => (window.__qualifyChimeCount || 0) >= want", arg=want, timeout=timeout_ms
    )


def test_customer_messages_sound_once_and_replies_do_not(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    chats = page._qualify_e2e_chats
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(f"{base}/")
    page.wait_for_function("!!window.qualifyChime", timeout=60_000)
    # Seeded chats existed before the page: one beat later, still silence.
    page.wait_for_timeout(35_000)
    assert _count(page) == 0

    audio = page.evaluate("document.documentElement.getAttribute('data-chime-audio')")
    if audio == "locked":
        notice = page.locator(".q-chime-notice")
        expect(notice).to_be_visible()
        expect(notice).to_contain_text("activa el sonido")
        _shot(page, "sonido-aviso-1280")
        notice.get_by_role("button", name="Activar sonido").click()
    else:
        page.evaluate("window.qualifyChime.enable()")
    expect(page.locator("html")).to_have_attribute("data-chime-audio", "ready")
    expect(page.locator(".q-chime-notice")).to_be_hidden()
    _wait_for_count(page, 1, 5_000)  # the test sound of «Activar sonido»
    played = _count(page)

    # The owner's reply moves the chat, not the customer instant: no sound.
    _bump(tenant_id, chats["whatsapp_open"], inbound=False)
    page.wait_for_timeout(40_000)
    assert _count(page) == played

    # A customer writes on WhatsApp: one sound.
    _bump(tenant_id, chats["whatsapp_open"], inbound=True)
    _wait_for_count(page, played + 1)
    page.wait_for_timeout(35_000)  # the next beat sees the same instant: no repeat
    assert _count(page) == played + 1

    # Instagram too, while the owner is on another screen (navigation keeps one beat),
    # and the message arrives late: sent 10 min ago, stored now (the fallback sync).
    page.goto(f"{base}/planner")
    page.wait_for_function("!!window.qualifyChime", timeout=60_000)
    played = _count(page)
    page.mouse.click(5, 5)  # a fresh document needs its own tap
    expect(page.locator("html")).to_have_attribute("data-chime-audio", "ready")
    page.evaluate("window.qualifyChime.test()")
    _bump(tenant_id, chats["instagram_open"], inbound=True, sent_ago=timedelta(minutes=10))
    _wait_for_count(page, played + 2)


def test_settings_show_the_state_and_mute(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    base = re.match(r"https?://[^/]+", page.url)[0]
    for width, height in ((1280, 900), (375, 812)):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(f"{base}/chats/ajustes")
        section = page.get_by_role("heading", level=2, name="Sonido de mensajes nuevos")
        expect(section).to_be_visible(timeout=60_000)
        page.wait_for_function("!!window.qualifyChime", timeout=60_000)
        if width == 375:
            _shot(page, "sonido-aviso-375")
        page.mouse.click(5, 5)  # any tap unlocks audio
        expect(page.locator("html")).to_have_attribute("data-chime-audio", "ready")
        main = page.locator("main")
        expect(main.get_by_text("Activado", exact=True)).to_be_visible()
        expect(main.get_by_role("button", name="Probar sonido")).to_be_visible()
        section.scroll_into_view_if_needed()
        _shot(page, f"sonido-ajustes-{width}")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        box = main.get_by_role("button", name="Probar sonido").bounding_box()
        assert box and box["height"] >= 44, box

    main.get_by_role("button", name="Silenciar").click()
    expect(page.locator("html")).to_have_attribute("data-chime-pref", "off")
    expect(main.get_by_text("Silenciado", exact=True)).to_be_visible()
    _shot(page, "sonido-ajustes-silenciado-375")
    # Muted: a ring from the server plays nothing.
    played = _count(page)
    future = int((datetime.now(UTC) + timedelta(seconds=1)).timestamp() * 1000)
    page.evaluate("at => window.qualifyChime.ring({t: 'x', at: at, now: Date.now()})", future)
    assert _count(page) == played
    main.get_by_role("button", name="Activar sonido").click()
    expect(page.locator("html")).to_have_attribute("data-chime-pref", "on")


def test_notice_on_a_phone_chat_leaves_the_reply_box_free(chats_page) -> None:  # noqa: ANN001
    """UX review (c): at 375 px the «activa el sonido» card must not cover the chat's
    reply box. Test Chrome allows audio by itself, so the page gets an audio player that
    stays «suspended» whatever the taps — the iPhone-like locked browser."""
    page = chats_page
    ids = page._qualify_e2e_chats
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 375, "height": 812})
    page.add_init_script(_LOCKED_AUDIO)
    page.goto(
        f"{base}/whatsapp?tab=chats&cuenta={ids['whatsapp_connection']}"
        f"&chat={ids['whatsapp_open']}&filtro=por-responder&desde=por-responder"
    )
    expect(page.locator(".q-chat-thread .q-chat-msg").first).to_be_visible(timeout=60_000)
    page.wait_for_function("!!window.qualifyChime", timeout=60_000)
    expect(page.locator("html")).to_have_attribute("data-chime-audio", "locked")
    notice = page.locator(".q-chime-notice")
    expect(notice).to_be_visible()
    expect(notice).not_to_have_attribute("role", "status")
    expect(notice).not_to_have_attribute("aria-live", "polite")
    composer = page.locator(".q-chat-thread .q-reply-box").first
    expect(composer).to_be_visible()
    card, box = notice.bounding_box(), composer.bounding_box()
    assert card and box
    assert card["y"] + card["height"] <= box["y"], (card, box)
    _shot(page, "sonido-aviso-chat-375")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    notice.get_by_role("button", name="Ahora no").click()
    expect(notice).to_be_hidden()
    expect(page.locator("html")).to_have_attribute("data-chime-later", "1")
    # «Ahora no» only hides the card: the sound stays on.
    expect(page.locator("html")).to_have_attribute("data-chime-pref", "on")


#: The visible foot against the card: the room between them (negative: on top of it), the
#: foot's buttons the card takes the tap from, and where the card's top edge is.
_FOOT_AND_CARD = """() => {
  const card = document.querySelector('.q-chime-notice').getBoundingClientRect();
  const foot = [...document.querySelectorAll('.q-step-foot')].find(f => f.getClientRects().length);
  const buttons = [...foot.querySelectorAll('button')].filter(b => b.getClientRects().length);
  const blocked = buttons.filter(b => {
    const r = b.getBoundingClientRect();
    const apart = r.right <= card.left || r.left >= card.right
      || r.bottom <= card.top || r.top >= card.bottom;
    const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return !apart || !b.contains(hit);
  }).map(b => b.innerText);
  const f = foot.getBoundingClientRect();
  return {gap: f.top - card.bottom, under: card.top - f.bottom, top: card.top, foot: f.height,
          width: f.width, footFromBottom: innerHeight - f.top, buttons: buttons.length, blocked};
}"""

#: Writes in the real foot's own reason line. The state that says the longest reason (a menu
#: with an order form that is not working) needs a Meta form, too costly to seed here.
_SAY = """text => {
  const line = [...document.querySelectorAll('.q-step-foot .q-step-reason')]
    .find(e => e.closest('.q-step-foot').getClientRects().length);
  line.textContent = text;
}"""


def _measure(page, state: str, size: tuple[int, int], reason: str = "") -> dict:  # noqa: ANN001
    page.set_viewport_size({"width": size[0], "height": size[1]})
    expect(page.locator(".q-chime-notice")).to_be_visible()
    expect(page.locator(".q-step-foot:visible").first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(500)  # the layout settles after the resize
    if reason:
        page.evaluate(_SAY, reason)
        page.wait_for_timeout(300)
    seen = page.evaluate(_FOOT_AND_CARD)
    print(state, f"{size[0]}x{size[1]}", seen)
    _shot(page, f"sonido-aviso-{state}-{size[0]}x{size[1]}")
    return seen


def _free(page, state: str, size: tuple[int, int], reason: str = "") -> None:  # noqa: ANN001
    """The card is whole on screen, above the foot and off its buttons."""
    seen = _measure(page, state, size, reason)
    ok = seen["buttons"] and not seen["blocked"] and seen["gap"] >= 4 and seen["top"] >= 0
    assert ok, (state, size, seen)


def _locked(page, url: str) -> None:  # noqa: ANN001
    """Load `url` as a browser that has not allowed audio, so the card is up."""
    page.add_init_script(_LOCKED_AUDIO)
    visit(page, url)


def _foot_is_free(page, state: str) -> None:  # noqa: ANN001
    # under 1200 px the foot may stack (a slot of 480 px or less); under 900 px the
    # suggestions are a sheet below the panel
    sizes = ((1280, 800), (1440, 900), (1200, 800), (900, 800), (800, 800), (641, 800))
    for size in sizes:
        _free(page, state, size)


def test_notice_sits_above_the_wizard_foot(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    """m-25463538: on a computer the card covered «Siguiente» and «Crear»."""
    page = signed_up_page
    tenant = page._qualify_e2e_tenant_id
    give_material(tenant)
    show_photos(tenant, OBJECTS_DIR)
    page.set_viewport_size({"width": 1280, "height": 800})
    page.add_init_script(_LOCKED_AUDIO)
    _to_say(app_server, page)  # puts the card off on the way: it is brought back here
    page.remove_locator_handler(page.get_by_role("button", name="Ahora no"))
    page.evaluate("sessionStorage.removeItem('qualify:chime-later')")
    expect(page).to_have_url(re.compile("paso=2"))
    visit(page, page.url)  # a new document: the card is back
    _foot_is_free(page, "paso2")
    # the longest reason, with the suggestions beside or under the panel
    for size in ((1200, 800), (900, 800), (641, 800), (844, 330)):
        _free(page, "paso2-long", size, MenuNeedsOrderFlow.message)
    visit(page, page.url)  # the foot's own reason line again
    page.set_viewport_size({"width": 1280, "height": 800})
    page.get_by_role("button", name="Sugerencias", exact=True).click()  # the panel, closed
    _foot_is_free(page, "paso2-closed")

    # by keyboard from here on, so a covered button fails the measure and not a click
    page.get_by_role("button", name="Siguiente").press("Enter")
    expect(page.locator("#q-step-reason-page")).not_to_have_text("")  # a taller foot
    _foot_is_free(page, "paso2-reason")

    page.locator("#q-context-field").fill("El almuerzo de hoy")
    page.get_by_role("button", name="Siguiente").press("Enter")
    expect(page).to_have_url(re.compile("paso=3"))
    _foot_is_free(page, "paso3")  # never press «Crear»


def test_notice_keeps_its_corner_when_nothing_is_under_it(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    """The sheet open (it holds the foot well up), a screen with no foot, and a phone."""
    page = signed_up_page
    page.set_viewport_size({"width": 800, "height": 600})
    _locked(page, f"{app_server}/create")
    expect(page.locator(".q-step-slot")).to_be_visible(timeout=60_000)
    page.locator(".q-assist-peek").click()
    expect(page.locator("#q-assist")).to_have_attribute("data-sheet", "true")
    page.wait_for_timeout(1000)  # the sheet slides up
    seen = _measure(page, "sheet-open", (800, 600))
    # under the foot, over the sheet
    assert seen["buttons"] and not seen["blocked"] and seen["under"] >= 0, seen

    page.set_viewport_size({"width": 1280, "height": 800})
    visit(page, f"{app_server}/planner")
    notice = page.locator(".q-chime-notice")
    expect(notice).to_be_visible(timeout=60_000)
    expect(page.locator(".q-step-slot")).to_have_count(0)
    card = notice.bounding_box()
    assert card and abs(800 - (card["y"] + card["height"]) - 20) <= 1, card

    page.set_viewport_size({"width": 360, "height": 740})
    visit(page, f"{app_server}/create")
    expect(page.locator(".q-step-slot")).to_be_visible(timeout=60_000)
    expect(notice).to_be_visible()
    card = notice.bounding_box()
    assert card and card["y"] <= 20, card
    _shot(page, "sonido-aviso-wizard-360")


def test_notice_sits_above_a_decision_foot(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page = signed_up_page
    draft = _seed_pieces(page)
    page.set_viewport_size({"width": 1200, "height": 800})
    _locked(page, f"{app_server}/drafts/{draft}")
    expect(page.locator(".q-decision-foot")).to_be_visible(timeout=60_000)
    sizes = ((1200, 800), (641, 800))
    for size in sizes:
        _free(page, "decision", size)
    for size in sizes:
        _free(page, "decision-long", size, MenuNeedsOrderFlow.message)


def test_notice_sits_above_a_foot_without_suggestions(chats_page, app_server: str) -> None:  # noqa: ANN001
    """Step 4 of the guided menu, and a short window (a phone lying on its side)."""
    page = chats_page
    _seed_menu(page._qualify_e2e_tenant_id, two_buttons=False)
    page.set_viewport_size({"width": 1200, "height": 800})
    _locked(page, f"{app_server}/chats/ajustes/whatsapp")
    page.locator(".q-chime-notice").get_by_role("button", name="Ahora no").wait_for(timeout=60_000)
    for step in (2, 3, 4):
        # a click, which waits while the menu is saving (Enter on a busy button is lost)
        page.get_by_role("button", name="Siguiente", exact=True).click()
        expect(page.get_by_text(f"Paso {step} de 4")).to_be_visible(timeout=30_000)
    expect(page.locator(".q-work")).to_have_count(0)
    for size in ((1200, 800), (641, 800), (844, 330)):
        _free(page, "menu", size, MenuNeedsOrderFlow.message)


def test_notice_on_a_touch_screen(app_server: str, browser) -> None:  # noqa: ANN001
    """A tablet at 1000 px has no hover: its suggestions are a sheet under the panel."""
    context = browser.new_context(
        viewport={"width": 1000, "height": 800}, has_touch=True, is_mobile=True
    )
    try:
        page = _open_business(app_server, context, scopes=None)
        _locked(page, f"{app_server}/create")
        assert page.evaluate("matchMedia('(hover: none)').matches")
        expect(page.locator(".q-step-slot")).to_be_visible(timeout=60_000)
        expect(page.locator(".q-assist-peek")).to_be_visible()
        _free(page, "touch", (1000, 800), MenuNeedsOrderFlow.message)
    finally:
        context.close()
