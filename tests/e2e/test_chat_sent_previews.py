"""m-25192037 (founder's report 2026-11-30): the owner's chat shows what the customer
received — the sticker, the photo with its caption (from its catalog source once the chat
copy is purged), a clear line when nothing is left, and the menu's list and buttons as
read-only options.

Seeded by `sent_preview_fixtures.seed_sent_previews` into the harness's database and fake
bucket; nothing reaches Meta or R2."""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest

from .conftest import OBJECTS_DIR, expect
from .sent_preview_fixtures import seed_sent_previews
from .test_chat_thread import _LOADED

pytestmark = pytest.mark.e2e

SHOTS = os.environ.get("QUALIFY_E2E_SHOTS_DIR", "")


def _shot(page, name: str) -> None:  # noqa: ANN001
    if SHOTS:
        page.screenshot(path=str(Path(SHOTS) / name), timeout=90_000, animations="disabled")


@pytest.mark.parametrize("width", [1280, 375])
def test_sent_sticker_photo_and_menu_are_previewed(chats_page, width: int) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    seed_sent_previews(
        page._qualify_e2e_tenant_id,
        uuid.UUID(ids["whatsapp_connection"]),
        OBJECTS_DIR,
    )
    page.set_viewport_size({"width": width, "height": 900})
    origin = re.match(r"https?://[^/]+", page.url)
    assert origin is not None
    page.goto(origin[0] + "/responder?tab=mensajes")
    # Sofía's last message is the business's: she is under «Abiertos», not «Por responder».
    # The server's answer to this load, then the chip's count (the list has been read): the
    # list takes its filter from the address as it loads, which undoes a press made sooner.
    page.wait_for_function(_LOADED, arg="main.q-panel", timeout=60_000)
    opened = page.get_by_role("button", name=re.compile(r"^Abiertos\s*\d")).first
    opened.click(timeout=60_000)
    expect(opened).to_have_attribute("aria-pressed", "true")
    row = page.locator(".q-conv-list .q-conv-row").filter(has_text="Sofía Rueda").first
    expect(row).to_be_visible(timeout=60_000)
    row.click()
    expect(page.locator(".q-chat-thread .q-chat-msg").first).to_be_visible(timeout=60_000)
    log = page.get_by_role("log", name="Mensajes")
    expect(log.get_by_role("img", name="Sticker que enviaste")).to_be_visible(timeout=60_000)
    sent_photo = log.get_by_role("img", name="Foto de Shawarma mixto que enviaste")
    expect(sent_photo).to_have_count(1)
    expect(sent_photo).to_be_visible()
    assert page.evaluate(
        "() => [...document.querySelectorAll('img')].filter(i => i.alt.endsWith('enviaste'))"
        ".every(i => i.complete && i.naturalWidth > 0)"
    )
    expect(log.get_by_text("Así quedó tu shawarma")).to_be_visible()
    expect(log.get_by_text("Foto enviada. Ya no la guardamos para verla aquí.")).to_be_visible()
    options = log.get_by_role("list", name="Opciones que vio tu cliente")
    expect(options).to_have_count(2)
    expect(log.get_by_text("Ver el menú")).to_be_visible()
    expect(log.get_by_text("Menú de la casa")).to_be_visible()
    expect(log.get_by_text("Pollo y carne")).to_be_visible()
    expect(log.get_by_text("Transferencia")).to_be_visible()
    # read-only: no option is a button or a focus stop
    assert options.first.get_by_role("button").count() == 0
    expect(log.get_by_text("Griega")).to_have_count(0)
    log.get_by_role("button", name="Ver 1 opción más").click()
    expect(log.get_by_text("Griega")).to_be_visible()
    expect(log.get_by_role("button", name="Ver menos")).to_be_visible()
    # the sent photo opens with the keyboard (a real button)
    log.get_by_role("button", name=re.compile("Shawarma mixto")).focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("dialog").get_by_text("Foto que enviaste")).to_be_visible()
    page.keyboard.press("Escape")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for name, label in (("arriba", "Sticker que enviaste"), ("menu", "Transferencia")):
        log.get_by_text(label).or_(
            log.get_by_role("img", name=label)
        ).first.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        _shot(page, f"chat-previews-{width}-{name}.png")
