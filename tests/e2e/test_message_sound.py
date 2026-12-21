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

from .conftest import expect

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
