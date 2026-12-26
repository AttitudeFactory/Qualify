"""Every text field is at least 16px on phones and touch screens (iOS enlarges the page
under that and leaves it enlarged); a desktop with a mouse keeps Radix's 14px.

Chats come from `chat_fixtures.seed_chats` (`chats_page`); the comment and its prepared
reply are seeded here. Nothing reaches Meta or R2 and nothing is sent.

«Botones» draws its «Nuevo botón» field only where quick replies are switched on: run
with `QUALIFY_QUICK_REPLIES=on` in the app's environment. Without it the panel shows a
notice instead, and the tests that need the field are reported as skipped (the touch ones
after checking every other screen).
"""

from __future__ import annotations

import math
import time
import uuid
from datetime import UTC, datetime

import pytest

from .conftest import expect
from .test_reply_box import _instagram, _open, _origin, _whatsapp

pytestmark = pytest.mark.e2e

PHONE = {"width": 360, "height": 780}
DESKTOP = {"width": 1280, "height": 800}
SIDEWAYS_PHONE = {"width": 844, "height": 390}

_FIELDS = ".rt-TextFieldInput, .rt-TextAreaInput"
_NEW_BUTTON = "Nuevo botón"
_NOT_CHECKED = (
    f"«{_NEW_BUTTON}» NOT checked: quick replies are off in this app "
    "(run it with QUALIFY_QUICK_REPLIES=on)"
)

_SIZES = """
(sel) => [...document.querySelectorAll(sel)]
  .filter((el) => el.offsetParent !== null && getComputedStyle(el).visibility !== 'hidden')
  .map((el) => [el.getAttribute('aria-label') || el.placeholder || el.name || el.tagName,
                parseFloat(getComputedStyle(el).fontSize)])
"""

# The long nowrap button «Aprobar y responder a @…» already overflows the panel while a reply is
# edited (a known older defect, out of scope here), so overflow is compared with our rule switched
# off instead of with zero.
_SIDEWAYS = """
(sel) => {
  const found = [];
  // A cross-origin sheet (a web font, linked or @imported) refuses to show its rules.
  const rulesOf = (owner) => {
    try { return owner.cssRules; } catch (e) { if (e.name !== 'SecurityError') throw e; }
  };
  const walk = (rules) => {
    for (const r of rules) {
      const inner = rulesOf(r.styleSheet || r);
      if (!inner) continue;
      if (r instanceof CSSMediaRule && r.media.mediaText.includes('pointer: coarse')
          && [...inner].some((c) => c.selectorText?.includes('.rt-TextFieldInput')
                                 && c.selectorText.includes('.rt-TextAreaInput'))) found.push(r);
      walk(inner);
    }
  };
  for (const sheet of document.styleSheets) walk(rulesOf(sheet) || []);
  if (!found.length) return null;
  const overflow = () => {
    const p = document.querySelector('.q-panel');
    const se = document.scrollingElement;
    return {panel: p ? p.scrollWidth - p.clientWidth : 0, page: se.scrollWidth - se.clientWidth};
  };
  const conditions = found.map((r) => r.media.mediaText);
  let off;
  try {
    found.forEach((r) => { r.media.mediaText = 'not all'; });
    off = overflow();
  } finally {
    found.forEach((r, i) => { r.media.mediaText = conditions[i]; });
  }
  const sticking = [...document.querySelectorAll(sel)]
    .filter((el) => el.offsetParent !== null && getComputedStyle(el).visibility !== 'hidden')
    .filter((el) => {
      const box = el.closest('.rt-TextFieldRoot, .rt-TextAreaRoot') || el;
      const panel = el.closest('.q-panel');
      const edge = Math.min(document.documentElement.clientWidth,
                            panel ? panel.getBoundingClientRect().right : Infinity);
      return box.getBoundingClientRect().right > edge + 1;
    })
    .map((el) => el.getAttribute('aria-label') || el.placeholder || el.name || el.tagName);
  return {off, on: overflow(), sticking};
}
"""


def _seed_comment(page) -> str:  # noqa: ANN001
    """One comment on a publication of the seeded Instagram account, with a reply waiting
    for approval. Returns the comment thread's id."""
    from qualify_api.inbox.models import Message, Thread
    from qualify_api.intent.models import CommentIntentResult
    from qualify_api.replies.models import CommentReplyDraft
    from qualify_shared.db.session import tenant_session

    tenant_id = page._qualify_e2e_tenant_id
    connection_id = uuid.UUID(page._qualify_e2e_chats["instagram_connection"])
    now = datetime.now(UTC)
    thread_id, message_id, intent_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    source_id = f"e2e-comment-{message_id.hex}"
    with tenant_session(tenant_id) as session:
        session.add(
            Thread(
                id=thread_id,
                tenant_id=tenant_id,
                connection_id=connection_id,
                channel="comment",
                external_thread_id=f"e2e-media-{thread_id.hex[:8]}",
                status="open",
                last_message_at=now,
                last_inbound_at=now,
            )
        )
        session.flush()
        session.add(
            Message(
                id=message_id,
                tenant_id=tenant_id,
                thread_id=thread_id,
                connection_id=connection_id,
                external_message_id=source_id,
                direction="inbound",
                author_username="vecina.e2e",
                text="¿Cuánto cuesta el shawarma?",
                posted_at=now,
                shape_version="e2e-fixture-1",
            )
        )
        session.flush()
        session.add(
            CommentIntentResult(
                id=intent_id,
                tenant_id=tenant_id,
                connection_id=connection_id,
                message_id=message_id,
                source_id=source_id,
                detector_version="e2e",
                pipeline_version="e2e",
                model_id="e2e-synthetic",
                confidences={"price": 0.9},
                commercial_intent=True,
            )
        )
        session.flush()
        session.add(
            CommentReplyDraft(
                tenant_id=tenant_id,
                connection_id=connection_id,
                message_id=message_id,
                source_id=source_id,
                intent_result_id=intent_id,
                gate_reason="commercial_intent",
                generator_version="e2e",
                generated_text="¡Hola! El mixto está a $ 25.000.",
                status="proposed",
            )
        )
    return str(thread_id)


def _sizes(page, screen: str) -> list[tuple[str, float]]:  # noqa: ANN001
    expect(page.locator(_FIELDS).locator("visible=true").first).to_be_visible(timeout=60_000)
    # A re-render can leave no field, or a detached one with an empty computed style (NaN), for
    # a moment: read again. A readable size is returned at once, right or wrong.
    deadline = time.monotonic() + 10
    while True:
        page.wait_for_timeout(400)
        sizes = [(name, size) for name, size in page.evaluate(_SIZES, _FIELDS)]
        unread = [name for name, size in sizes if math.isnan(size)]
        if (sizes and not unread) or time.monotonic() >= deadline:
            break
    assert sizes, f"{screen}: no text field found"
    assert not unread, f"{screen}: no font size could be read for {unread}"
    return sizes


def _comment_screens(page, thread_id: str) -> None:  # noqa: ANN001
    """The publication's comments, with the reply waiting for approval."""
    page.goto(f"{_origin(page)}/responder?tab=comentarios&publicacion={thread_id}")
    expect(page.get_by_placeholder("Buscar en los comentarios...")).to_be_visible(timeout=60_000)


def _edit_reply(page) -> None:  # noqa: ANN001
    page.get_by_role("button", name="Editar", exact=True).first.click()
    expect(page.get_by_role("textbox", name="Tu respuesta").first).to_be_visible()


def _open_buttons(page) -> bool:  # noqa: ANN001
    """Opens «Botones». True with «Nuevo botón» on screen, False where the app says quick
    replies are switched off; neither of the two fails."""
    from qualify_api.followups.capabilities import Capabilities, Capability

    from Qualify.conversations_vm import build_feature_vm

    notice = build_feature_vm(Capabilities().availability(Capability.QUICK_REPLIES)).notice
    page.locator(".q-chat-thread .q-reply-box").get_by_role("button", name="Botones").click()
    expect(page.get_by_role("button", name="Cerrar los botones")).to_be_visible()
    field = page.get_by_role("textbox", name=_NEW_BUTTON)
    off = page.get_by_text(notice)
    expect(field.or_(off).first).to_be_visible()
    if off.is_visible():
        return False
    expect(field).to_be_visible()
    return True


def _check_touch(page, thread_id: str, *, phone: bool) -> None:  # noqa: ANN001
    ids = page._qualify_e2e_chats
    failures: list[str] = []

    def measure(screen: str) -> list[str]:
        sizes = _sizes(page, screen)
        failures.extend(f"{screen}: «{name}» is {size}px" for name, size in sizes if size < 16)
        if phone:
            sideways = page.evaluate(_SIDEWAYS, _FIELDS)
            assert sideways, f"{screen}: the 16px media rule was not found in the page's CSS"
            off, on = sideways["off"], sideways["on"]
            if on["panel"] > off["panel"] or on["page"] > off["page"]:
                failures.append(f"{screen}: the rule adds sideways scroll, off {off}, on {on}")
            failures.extend(
                f"{screen}: «{name}» sticks out on the right" for name in sideways["sticking"]
            )
        return [name for name, _ in sizes]

    _open(page, _instagram(ids, "instagram_open"))
    measure("instagram chat")
    quick_replies = _open_buttons(page)
    measured = measure("instagram chat with «Botones» open")
    if quick_replies:
        assert _NEW_BUTTON in measured, f"«{_NEW_BUTTON}» was not measured: {measured}"
    _open(page, _whatsapp(ids, "whatsapp_open"))
    measure("whatsapp chat")
    _comment_screens(page, thread_id)
    measure("comments of a publication")
    _edit_reply(page)
    measure("editing a comment reply")
    page.goto(f"{_origin(page)}/settings")
    measure("settings")
    assert not failures, "\n".join(failures)
    if not quick_replies:
        pytest.skip(_NOT_CHECKED)


def test_fields_are_16px_on_a_phone(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    thread_id = _seed_comment(page)
    page.set_viewport_size(PHONE)
    _check_touch(page, thread_id, phone=True)


def test_fields_are_16px_on_a_touch_screen_held_sideways(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    thread_id = _seed_comment(page)
    page.set_viewport_size(SIDEWAYS_PHONE)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
    try:
        assert page.evaluate("matchMedia('(pointer: coarse)').matches")
        _check_touch(page, thread_id, phone=False)
    finally:
        cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": False})


def test_comment_search_keeps_14px_with_a_mouse(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    thread_id = _seed_comment(page)
    page.set_viewport_size(DESKTOP)
    _comment_screens(page, thread_id)
    assert not page.evaluate("matchMedia('(pointer: coarse)').matches")
    search = page.get_by_placeholder("Buscar en los comentarios...")
    expect(search).to_have_css("font-size", "14px")


def test_new_button_field_keeps_14px_with_a_mouse(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    page.set_viewport_size(DESKTOP)
    _open(page, _instagram(page._qualify_e2e_chats, "instagram_open"))
    if not _open_buttons(page):
        pytest.skip(_NOT_CHECKED)
    expect(page.get_by_role("textbox", name=_NEW_BUTTON)).to_have_css("font-size", "14px")
