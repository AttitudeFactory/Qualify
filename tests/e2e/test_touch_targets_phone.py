"""m-25434927: at 360 px each listed control has a touch area of at least 44 px that no
neighbour overlaps; at 1280 px their heights are the ones they had before.

The words beside a switch toggle it too, once per tap.

A touch area is what `elementFromPoint` answers with the control (itself, a child, its
pseudo-element or the label around it), probed up and down from its centre.
With QUALIFY_E2E_SHOTS set, both widths write screenshots (light and dark) and the measured
heights there.

Nothing is approved, sent or generated: seeded rows, one tag put on an event, and switches
toggled.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from .chat_fixtures import seed_cash_method
from .conftest import expect
from .test_menu_propose import _seed as _seed_menu
from .test_piece_ad_destination import _seed_piece
from .test_planner_own_upload import _open_step_one, _seed_ready_piece, _skip_without_fake_bucket
from .test_reply_box import _open, _whatsapp
from .test_variations_refusal import _seed as _seed_drafts

pytestmark = pytest.mark.e2e

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")

#: Heights at 1280 × 800 before this change: the desktop must not move.
_DESKTOP: dict[str, float] = {
    "Descargar": 32,
    "Editar texto": 32,
    "Nueva campaña": 32,
    "review switch": 20,
    "duration": 32,
    "duration option": 32,
    "type select": 32,
    "format option": 24,
    "type select option": 32,
    "Eliminar grupo": 32,
    "Agregar producto": 40,
    "empty picker": 40,
    "goal chip": 32,
    "last goal chip": 32,
    "Etiqueta": 24,
    "Ver y cambiar": 40,
    "Instagram": 40,
    "TikTok": 40,
    "payments switch 0": 20,
    "planner switch 0": 24,
    "settings switch 0": 24,
    "Botón 1": 44,
    "Botón 3": 44,
}

#: The control's box, its touch height around its centre and the controls whose area its
#: own overlaps.
_MEASURE_JS = """(el) => {
  el.scrollIntoView({block: 'center', inline: 'nearest'});
  const r = el.getBoundingClientRect();
  const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  const own = (h) => !!h && (h === el || el.contains(h) || h.closest('label')?.contains(el));
  const hit = (dy) => own(document.elementFromPoint(cx, cy + dy));
  let up = 0, down = 0;
  while (up < 60 && hit(-(up + 0.5))) up += 0.5;
  while (down < 60 && hit(down + 0.5)) down += 0.5;
  const area = (e) => {
    const b = e.getBoundingClientRect();
    const box = {l: b.left, r: b.right, t: b.top, b: b.bottom};
    const after = getComputedStyle(e, '::after');
    if (e.matches('.rt-SwitchRoot') && after.content !== 'none') {
      const w = parseFloat(after.width), h = parseFloat(after.height);
      const x = b.left + b.width / 2, y = b.top + b.height / 2;
      return {l: x - w / 2, r: x + w / 2, t: y - h / 2, b: y + h / 2};
    }
    return box;
  };
  const mine = area(el);
  const others = [...document.querySelectorAll(
    'button, a[href], input:not([type=hidden]), textarea, label, [role=switch], [role=radio],'
    + ' [role=option], [title="Quitar etiqueta"]')];
  const clashes = others.filter((o) => {
    if (o === el || o.contains(el) || el.contains(o)) return false;
    // clipped away, or floating over the page (the bars the content scrolls under)
    for (let p = o; p; p = p.parentElement)
      if (['fixed', 'sticky'].includes(getComputedStyle(p).position) && !p.contains(el))
        return false;
    const s = getComputedStyle(o);
    if (s.visibility !== 'visible' || s.pointerEvents === 'none') return false;
    const b = area(o);
    if (b.r - b.l < 2 || b.b - b.t < 2) return false;
    return Math.min(mine.r, b.r) - Math.max(mine.l, b.l) > 0.5
      && Math.min(mine.b, b.b) - Math.max(mine.t, b.t) > 0.5;
  }).map((o) => (o.getAttribute('aria-label') || o.innerText || o.tagName).trim().slice(0, 40));
  return {height: Math.round(r.height * 10) / 10, touch: up + down,
          clashes};
}"""

#: How far the «+» of «Etiqueta» starts from the glyph of its «Etiquetas» heading.
_TAG_OFFSET_JS = """() => {
  const add = document.querySelector('.q-tag-add');
  const heading = add.closest('.q-panel-section').querySelector('svg');
  const x = (e) => e.getBoundingClientRect().left;
  return Math.round(x(add.querySelector('svg')) - x(heading));
}"""


class _Audit:
    """Measures the listed controls of one width and collects what fails."""

    def __init__(self, page: Any, width: int) -> None:
        self.page = page
        self.width = width
        self.measured: dict[str, dict[str, Any]] = {}
        self.failures: list[str] = []

    def one(self, name: str, locator: Any) -> None:
        target = locator.locator("visible=true").first
        try:
            expect(target).to_be_visible(timeout=15_000)
        except AssertionError:
            self.failures.append(f"{name}: not on the screen")
            return
        self.page.wait_for_timeout(300)
        got = target.evaluate(_MEASURE_JS)
        self.measured[name] = got
        if self.width == 360:
            if got["touch"] < 43.5:
                self.failures.append(f"{name}: touch area {got['touch']} px")
            if got["clashes"]:
                self.failures.append(f"{name}: overlaps {got['clashes']}")
        elif (was := _DESKTOP.get(name)) is None:
            self.failures.append(f"{name}: {got['height']} px, no desktop height in _DESKTOP")
        elif got["height"] != was:
            self.failures.append(f"{name}: {got['height']} px, was {was}")

    def screen(self, name: str) -> None:
        """No sideways scroll, and the screenshots of the screen as it stands."""
        sideways = self.page.evaluate(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        if sideways > 0:
            self.failures.append(f"{name}: {sideways} px of sideways scroll")
        if not _SHOTS:
            return
        Path(_SHOTS).mkdir(parents=True, exist_ok=True)
        for theme in ("light", "dark"):
            self.page.evaluate(
                "t => { const c = document.documentElement.classList;"
                " c.remove('light', 'dark'); c.add(t); }",
                theme,
            )
            self.page.wait_for_timeout(500)
            path = Path(_SHOTS) / f"{name}-{self.width}-{theme}.png"
            self.page.screenshot(path=str(path), animations="disabled")


def _schedule(tenant_id: uuid.UUID, user_id: uuid.UUID, draft_id: uuid.UUID) -> None:
    """One publication of the week and a tag to give it, so «Tu semana» has a window to open."""
    from qualify_api.planner.models import CalendarEvent
    from qualify_api.planner.repository import PostgresPlannerRepository
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        connection = session.execute(
            text("SELECT id FROM social_connections WHERE platform = 'instagram' LIMIT 1")
        ).scalar_one()
        brand = session.execute(
            text("SELECT brand_id FROM content_drafts WHERE id = :d"), {"d": draft_id}
        ).scalar_one()
        session.execute(
            text("UPDATE content_drafts SET status = 'approved' WHERE id = :d"), {"d": draft_id}
        )
        event_id = uuid.uuid4()
        session.add(
            CalendarEvent(
                id=event_id,
                tenant_id=tenant_id,
                brand_id=brand,
                post_id=draft_id,
                connection_id=connection,
                scheduled_at=datetime.now(UTC) + timedelta(hours=2),
                scheduled_tz="America/Bogota",
                status="scheduled",
                destination="post",
                created_by_user_id=user_id,
            )
        )
    PostgresPlannerRepository().add_tag(tenant_id=tenant_id, name="Promo", color="blue")


def _visit(app_server: str, page: Any, path: str) -> None:
    page.goto(app_server + path)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1_000)


def _to_format_step(app_server: str, page: Any) -> None:
    """Crear, at «Cómo la quieres» of a script to record: the step with «Duración»."""
    _visit(app_server, page, "/create")
    expect(page.locator(".q-step-count").first).to_be_visible(timeout=30_000)
    kind = page.get_by_text("Guion para grabar", exact=True).locator("visible=true")
    more = page.get_by_text("Cambiar", exact=True).locator("visible=true")
    expect(kind.or_(more).first).to_be_visible(timeout=15_000)
    if not kind.count():
        more.first.click()
    kind.last.click()
    segmented = page.locator(".rt-SegmentedControlRoot").locator("visible=true")
    for _ in range(3):
        page.wait_for_timeout(1_500)
        if segmented.count():
            return
        context = page.locator("#q-context-field")
        if context.is_visible():
            context.fill("Arepas de queso recién hechas para hoy")
            context.blur()
        page.get_by_role("button", name="Siguiente").click()
    expect(segmented.first).to_be_visible()


def _toggle_off_centre(audit: _Audit, switch: Any) -> None:
    """A tap 20 px above, and one 20 px below, the middle of a switch flips it."""
    page = audit.page
    for offset in (-20, 20):
        switch.evaluate("el => el.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(500)
        before = switch.get_attribute("aria-checked")
        box = switch.bounding_box()
        assert box is not None
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2 + offset)
        try:
            expect(switch).not_to_have_attribute("aria-checked", before, timeout=10_000)
        except AssertionError:
            audit.failures.append(f"switch: a tap at {offset:+} px did not toggle it")


@pytest.mark.parametrize("width", [360, 1280])
def test_touch_targets(app_server: str, chats_page, width: int) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    user_id = page._qualify_e2e_user_id
    ids = page._qualify_e2e_chats
    drafts = _seed_drafts(tenant_id, user_id)
    text_piece, _ = _seed_piece(tenant_id, user_id)
    _schedule(tenant_id, user_id, drafts[0])
    seed_cash_method(tenant_id)
    page.set_viewport_size({"width": width, "height": 740 if width == 360 else 800})
    later = page.locator(".q-chime-notice button", has_text="Ahora no")  # CSS: dialogs aria-hide it
    page.add_locator_handler(later, lambda: later.dispatch_event("click"))  # may sit under a dialog
    audit = _Audit(page, width)
    button = page.get_by_role

    _visit(app_server, page, f"/drafts/{text_piece}")
    for name in ("Descargar", "Editar texto", "Nueva campaña"):
        audit.one(name, button("button", name=name, exact=True))
    audit.one("review switch", page.locator("main .rt-SwitchRoot"))
    audit.screen("review")

    _to_format_step(app_server, page)
    segmented = page.locator(".rt-SegmentedControlRoot").locator("visible=true").first
    audit.one("duration", segmented)
    audit.one("duration option", segmented.locator(".rt-SegmentedControlItem").first)
    kind = button("combobox", name="Tipo de publicación")
    audit.one("type select", kind)
    formats = page.locator("main [role=radiogroup][aria-label=Formato] [role=radio]")
    audit.one("format option", formats)
    audit.screen("create-format")
    kind.click()
    audit.one("type select option", button("option"))
    page.keyboard.press("Escape")

    _visit(app_server, page, "/create?modo=variaciones")
    audit.one("Eliminar grupo", button("button", name="Eliminar grupo"))
    audit.one("Agregar producto", button("link", name="Agregar producto"))
    audit.screen("variations")

    _visit(app_server, page, "/planner")
    card = page.locator(".q-plist-card" if width == 360 else ".q-cal-chip")
    card.locator("visible=true").first.click()
    audit.one("goal chip", page.locator(".q-goal-chip"))
    audit.one("last goal chip", page.locator(".q-goal-chip").last)
    add_tag = button("button", name="Etiqueta", exact=True)
    audit.one("Etiqueta", add_tag)
    # untagged, it starts where its heading does; tagged, it is the chip's neighbour
    if width == 360:
        off = page.evaluate(_TAG_OFFSET_JS)
        if abs(off) > 1:
            audit.failures.append(f"Etiqueta: {off} px off its heading")
    add_tag.click()
    page.get_by_role("menuitem", name="Promo").click()
    expect(page.get_by_title("Quitar etiqueta")).to_be_visible(timeout=15_000)
    audit.one("Etiqueta", add_tag)
    audit.screen("week-window")
    page.keyboard.press("Escape")

    _visit(app_server, page, "/brand/kit")
    audit.one("Ver y cambiar", button("button", name="Ver y cambiar"))
    audit.screen("brand")

    _visit(app_server, page, "/brand/connect")
    audit.one("Instagram", button("button", name="Instagram", exact=True))
    audit.one("TikTok", button("button", name="TikTok", exact=True))
    audit.screen("connect")

    for name, path in (
        ("payments", "/chats/ajustes/formas-de-pago"),
        ("planner", "/planner"),
        ("settings", "/settings"),
    ):
        _visit(app_server, page, path)
        switches = page.locator("main .rt-SwitchRoot").locator("visible=true")
        expect(switches.first).to_be_visible(timeout=15_000)
        for index in range(min(switches.count(), 3)):
            audit.one(f"{name} switch {index}", switches.nth(index))
        audit.screen(f"switch-{name}")
    if width == 360:
        _toggle_off_centre(audit, switches.first)

    _open(page, _whatsapp(ids, "whatsapp_open"))
    page.locator(".q-chat-thread .q-reply-tools button", has_text="Botones").click()
    for index in (1, 3):
        field = f".rt-TextFieldRoot:has([aria-label='Botón {index}'])"
        audit.one(f"Botón {index}", page.locator(field))
    audit.screen("chat-buttons")

    if _SHOTS:
        Path(_SHOTS, f"measured-{width}.json").write_text(
            json.dumps(audit.measured, indent=1, ensure_ascii=False), "utf-8"
        )
    assert not audit.failures, "\n".join(audit.failures)


@pytest.mark.parametrize("width", [360, 1280])
def test_add_product_in_the_empty_picker(app_server: str, signed_up_page, width: int) -> None:  # noqa: ANN001
    page = signed_up_page
    page.set_viewport_size({"width": width, "height": 740 if width == 360 else 800})
    later = page.locator(".q-chime-notice button", has_text="Ahora no")  # CSS: dialogs aria-hide it
    page.add_locator_handler(later, lambda: later.dispatch_event("click"))  # may sit under a dialog
    audit = _Audit(page, width)
    _visit(app_server, page, "/create")
    page.get_by_role("button", name="Elegir producto").locator("visible=true").first.click()
    drawer = page.locator(".q-drawer")
    audit.one("empty picker", drawer.get_by_role("link", name="Agregar producto"))
    audit.screen("empty-picker")
    assert not audit.failures, "\n".join(audit.failures)


def _taps_once(page: Any, name: str, words: str) -> None:
    """A tap on the words, and one on the switch, each flips it exactly once."""
    switch = page.get_by_role("switch", name=name)
    expect(switch).to_be_visible(timeout=15_000)
    for target in (page.get_by_text(words, exact=True).locator("visible=true"), switch):
        before = switch.get_attribute("aria-checked")
        after = "false" if before == "true" else "true"
        target.click()
        expect(switch).to_have_attribute("aria-checked", after, timeout=10_000)
        page.wait_for_timeout(1_500)  # a second toggle of the same tap would have landed
        expect(switch).to_have_attribute("aria-checked", after)


@pytest.mark.parametrize("width", [360, 1280])
def test_switch_words_toggle(app_server: str, chats_page, width: int) -> None:  # noqa: ANN001
    _skip_without_fake_bucket()
    page = chats_page
    _seed_ready_piece(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    _seed_menu(page._qualify_e2e_tenant_id)
    page.set_viewport_size({"width": width, "height": 800})
    later = page.locator(".q-chime-notice button", has_text="Ahora no")  # CSS: dialogs aria-hide it
    page.add_locator_handler(later, lambda: later.dispatch_event("click"))  # may sit under a dialog

    _open_step_one(page, app_server)
    page.locator(".q-drawer .q-tile-grid .q-tile").nth(1).click()
    switch = page.get_by_role("switch", name="Repetir cada semana")
    more = page.get_by_role("button", name="Más opciones")
    following = page.get_by_role("button", name="Siguiente")
    expect(more.or_(following).first).to_be_visible(timeout=30_000)
    if not more.count():
        following.click()
    more.click()
    expect(switch).to_be_visible(timeout=15_000)
    _taps_once(page, "Repetir cada semana", "Repetir cada semana")

    _visit(app_server, page, "/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    page.get_by_role("combobox", name="Ir a…").click(timeout=60_000)
    page.get_by_role("option", name="Cuando te escriben").click()
    if width == 360:
        page.get_by_role("button", name="Editar Cuando te escriben").click()
    else:
        expect(page.locator(".react-flow__node-entry:focus")).to_have_count(1)
        page.keyboard.press("Enter")
    _taps_once(page, "Responder al primer mensaje", "Responder al primer mensaje")
