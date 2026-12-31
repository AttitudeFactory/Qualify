"""m-25434920: a closed window gives the focus back to the button that opened it, an opened
chat takes it, and the focus ring reaches 3:1. Walked with the keyboard, as its users do.

Seeded per test; nothing reaches Meta or R2 and nothing is sent or generated.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from .conftest import OBJECTS_DIR, _open_business, expect

pytestmark = pytest.mark.e2e

PHONE = {"width": 360, "height": 780}
DESKTOP = {"width": 1280, "height": 800}
SIZES = [pytest.param(DESKTOP, id="1280"), pytest.param(PHONE, id="360")]
_WINDOW = "[role=dialog], [role=alertdialog]"
_WHERE = """() => {
  const el = document.activeElement;
  if (!el || el === document.body) return 'the top of the page';
  return `${el.tagName} «${(el.getAttribute('aria-label') || el.textContent).trim()}»`;
}"""
_FOCUSED = "(el) => el === document.activeElement"


def _visible(page, name):  # noqa: ANN001, ANN202
    return page.get_by_role("button", name=name).locator("visible=true")


def _press(page, control) -> None:  # noqa: ANN001
    """Reach the control with Tab, as the keyboard does, and press Enter."""
    away, back = "Tab", "Shift+Tab"
    for _ in range(5):
        # the first or the last control of the page has nothing on one of its sides
        control.focus()
        page.keyboard.press(away)
        page.keyboard.press(back)
        away, back = back, away
        if control.evaluate(_FOCUSED):
            break
        page.wait_for_timeout(500)
    assert control.evaluate(_FOCUSED), page.evaluate(_WHERE)
    page.keyboard.press("Enter")


def _close(page, how: str) -> None:  # noqa: ANN001
    window = page.locator(_WINDOW).locator("visible=true").last
    expect(window).to_be_visible()
    if how == "Escape":
        # the window is up once it holds the focus
        page.wait_for_function(
            "() => !!document.activeElement.closest('[role=dialog], [role=alertdialog]')"
        )
        page.keyboard.press("Escape")
    else:
        window.get_by_role("button", name=how, exact=True).first.focus()
        page.keyboard.press("Enter")


def _wait_focus(page, control, what: str) -> None:  # noqa: ANN001
    """The focus reaches the control and stays there."""
    try:
        for pause in (0, 700):
            page.wait_for_timeout(pause)
            page.wait_for_function(_FOCUSED, arg=control.element_handle(), timeout=6_000)
    except Exception:  # noqa: BLE001 — say where it is instead of a bare timeout
        pytest.fail(f"{what}: the focus is on {page.evaluate(_WHERE)}")


def _seed_pieces(page) -> uuid.UUID:  # noqa: ANN001
    """One piece to review (returned) and two approved ones."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    from . import test_variations_refusal as variations
    from .test_planner_own_upload import _jpeg, _seed_ready_piece

    tenant_id, user_id = page._qualify_e2e_tenant_id, page._qualify_e2e_user_id
    drafts = variations._seed(tenant_id, user_id)
    with tenant_session(tenant_id) as session:
        for key in session.scalars(text("SELECT object_key FROM image_assets")):
            path = OBJECTS_DIR / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(_jpeg((400, 500), (214, 120, 40)))
    for _ in range(2):
        _seed_ready_piece(tenant_id, user_id)
    return drafts[0]


def _seed_comment(page) -> None:  # noqa: ANN001
    from qualify_api.inbox.monitoring import MediaMetadata
    from qualify_api.inbox.repository import PostgresInboxRepository
    from qualify_shared.social.ig_shapes import IGComment

    tenant_id = page._qualify_e2e_tenant_id
    connection_id = uuid.UUID(page._qualify_e2e_chats["instagram_connection"])
    now = datetime.now(UTC)
    repo = PostgresInboxRepository()
    repo.set_media_monitored(
        tenant_id=tenant_id,
        connection_id=connection_id,
        external_media_id="e2e-reel",
        monitored=True,
        metadata=MediaMetadata(
            posted_at=now - timedelta(days=2),
            caption="Arepas de queso recién hechas",
            permalink="https://www.instagram.com/p/E2E/",
            media_product_type="FEED",
            media_type="IMAGE",
        ),
        fetched_at=now,
    )
    repo.upsert_comment(
        tenant_id=tenant_id,
        connection_id=connection_id,
        external_media_id="e2e-reel",
        comment=IGComment.model_validate(
            {
                "id": f"e2e-{uuid.uuid4().hex[:8]}",
                "text": "¿Hacen domicilios?",
                "username": "laura.g",
                "timestamp": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S+0000"),
            }
        ),
    )


@pytest.mark.parametrize("size", SIZES)
def test_a_closed_window_gives_the_focus_back(chats_page, app_server: str, size: dict) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_shop_details

    page = chats_page
    page.set_viewport_size(size)
    draft = _seed_pieces(page)
    seed_shop_details(page._qualify_e2e_tenant_id)
    lost = []
    for route, name, button in (
        ("/planner", "Programar publicación", "Cerrar"),
        ("/planner", re.compile("^Filtros"), "Ver mi semana"),
        ("/catalog", "Agregar producto", "Cerrar"),
        ("/chats/ajustes/formas-de-pago", re.compile("^Agregar forma de pago"), "Cerrar"),
        ("/aprobados", "Descartar", "Cancelar"),
        (f"/drafts/{draft}", "Descartar", "Cancelar"),
        (f"/drafts/{draft}", "Pedir otra versión", "Cancelar"),
    ):
        page.goto(app_server + route)
        opener = _visible(page, name).first
        expect(opener).to_be_enabled(timeout=60_000)
        page.wait_for_timeout(1_500)  # the page's first reads redraw it
        for how in ("Escape", button):
            _press(page, opener)
            _close(page, how)
            expect(page.locator(_WINDOW).locator("visible=true")).to_have_count(0)
            page.wait_for_timeout(800)
            if not opener.evaluate(_FOCUSED):
                lost.append(f"{route} {name} by {how}: {page.evaluate(_WHERE)}")

    # opened from an entry of a menu: back to the menu's button
    page.goto(app_server + "/chats/ajustes/formas-de-pago")
    more = _visible(page, re.compile("^Más opciones para")).first
    expect(more).to_be_visible(timeout=60_000)
    for entry, how in (("Editar", "Escape"), (re.compile("Eliminar|Borrar|Quitar"), "Escape")):
        _press(page, more)
        item = page.get_by_role("menuitem", name=entry)
        expect(item).to_be_visible()
        item.focus()
        page.keyboard.press("Enter")
        expect(item).to_have_count(0)
        _close(page, how)
        expect(page.locator(_WINDOW).locator("visible=true")).to_have_count(0)
        page.wait_for_timeout(800)
        if not more.evaluate(_FOCUSED):
            lost.append(f"menu › {entry} by {how}: {page.evaluate(_WHERE)}")
    assert not lost, "\n".join(lost)


def test_a_window_over_another_gives_the_focus_back_to_it(chats_page, app_server: str) -> None:  # noqa: ANN001
    """«¿Salir sin guardar?» over a product's editor: staying returns inside the editor, and
    leaving closes both and returns to the product's button."""
    page = chats_page
    page.set_viewport_size(DESKTOP)
    _seed_pieces(page)
    page.goto(app_server + "/catalog")
    opener = _visible(page, re.compile("^Editar")).first
    expect(opener).to_be_enabled(timeout=60_000)
    page.wait_for_timeout(1_500)
    _press(page, opener)
    editor = page.get_by_role("dialog")
    name = editor.get_by_placeholder("Shawarma mixto").first
    expect(name).to_be_visible()
    name.fill("Arepa con todo")
    name.press("Tab")
    page.wait_for_timeout(700)
    ask = page.get_by_role("alertdialog")
    page.keyboard.press("Escape")
    expect(ask).to_be_visible()
    page.keyboard.press("Escape")
    expect(ask).to_have_count(0)
    page.wait_for_timeout(800)
    assert editor.evaluate("(el) => el.contains(document.activeElement)"), page.evaluate(_WHERE)
    page.keyboard.press("Escape")
    expect(ask).to_be_visible()
    ask.get_by_role("button", name="Salir sin guardar").focus()
    page.keyboard.press("Enter")
    expect(page.locator(_WINDOW).locator("visible=true")).to_have_count(0)
    _wait_focus(page, opener, "both windows closed")


@pytest.mark.parametrize("size", SIZES)
def test_a_discarded_card_hands_the_focus_to_the_next(chats_page, app_server: str, size) -> None:  # noqa: ANN001
    """The opener leaves with its card: the next card's button, then the heading."""
    page = chats_page
    page.set_viewport_size(size)
    _seed_pieces(page)
    page.goto(app_server + "/aprobados")
    discard = _visible(page, "Descartar")
    expect(discard).to_have_count(2, timeout=60_000)
    page.wait_for_timeout(1_500)
    for left in (1, 0):
        _press(page, discard.first)
        yes = page.get_by_role("alertdialog").get_by_role("button", name="Sí, descartar")
        yes.focus()
        page.keyboard.press("Enter")
        expect(discard).to_have_count(left, timeout=20_000)
        if left:
            _wait_focus(page, discard.first, "one card left")
    page.wait_for_timeout(3_000)  # the heading waits for a list being drawn again
    where = page.evaluate(_WHERE)
    assert re.match(r"H[1-4] |BUTTON |A ", where), where
    assert page.evaluate("() => !!document.activeElement.closest('main')"), where


@contextmanager
def _slow_discard(tenant_id: uuid.UUID, seconds: int, *, fails: bool) -> Iterator[None]:
    """TEST database only: discarding a piece of this business takes a while, then works
    or fails."""
    from sqlalchemy import create_engine, text
    from testdb import TEST_DEFAULTS  # on sys.path by the root conftest

    name = f"e2e_slow_discard_{uuid.uuid4().hex[:8]}"
    dsn = os.environ.get("QUALIFY_MIGRATION_DSN", TEST_DEFAULTS["QUALIFY_MIGRATION_DSN"])
    engine = create_engine(dsn, isolation_level="AUTOCOMMIT")
    end = "RAISE EXCEPTION 'e2e: not discarded';" if fails else "RETURN NEW;"
    try:
        with engine.connect() as db:
            database = db.scalar(text("SELECT current_database()"))
            assert database.endswith("_test"), f"refusing to add a trigger to {database}"
            db.execute(
                text(
                    f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                    f"PERFORM pg_sleep({seconds}); {end} END $$"
                )
            )
            db.execute(
                text(
                    f"CREATE TRIGGER {name} BEFORE UPDATE ON content_drafts FOR EACH ROW "
                    f"WHEN (NEW.tenant_id = '{uuid.UUID(str(tenant_id))}' "
                    f"AND NEW.status = 'rejected') EXECUTE FUNCTION {name}()"
                )
            )
        yield
    finally:
        with engine.connect() as db:
            db.execute(text(f"DROP TRIGGER IF EXISTS {name} ON content_drafts"))
            db.execute(text(f"DROP FUNCTION IF EXISTS {name}()"))
        engine.dispose()


@pytest.mark.parametrize(
    ("seconds", "fails", "tab"),
    [
        pytest.param(5, True, False, id="fails"),
        pytest.param(5, False, False, id="works"),
        pytest.param(5, True, True, id="fails-tab"),
        pytest.param(5, False, True, id="works-tab"),
        pytest.param(14, True, False, id="fails-late"),
        pytest.param(14, False, False, id="works-late"),
    ],
)
def test_a_slow_discard_never_lends_the_focus_to_another_card(
    chats_page,  # noqa: ANN001
    app_server: str,
    seconds: int,
    fails: bool,
    tab: bool,
) -> None:
    """While the server works on card A, B's «Descartar» does not take the focus: it waits,
    on A's own card once Tab is pressed or after ten seconds. A failure returns it to A."""
    page = chats_page
    page.set_viewport_size(DESKTOP)
    _seed_pieces(page)
    page.goto(app_server + "/aprobados")
    discard = _visible(page, "Descartar")
    expect(discard).to_have_count(2, timeout=60_000)
    page.wait_for_timeout(1_500)
    first, second = discard.nth(0).element_handle(), discard.nth(1).element_handle()
    card = first.evaluate_handle("(el) => el.closest('.q-gcard')")
    page.evaluate(
        """([a, card]) => { window.__other = 0;
          document.addEventListener('focusin', (e) => {
            // once A has left, B is where the focus belongs
            if (a.isConnected && card.contains(e.target)) window.__other += 1; }); }""",
        [first, second.evaluate_handle("(el) => el.closest('.q-gcard')")],
    )
    with _slow_discard(page._qualify_e2e_tenant_id, seconds, fails=fails):
        _press(page, discard.first)
        page.evaluate("() => { window.__other = 0; }")
        page.get_by_role("alertdialog").get_by_role("button", name="Sí, descartar").focus()
        page.keyboard.press("Enter")
        page.wait_for_function("(el) => el.disabled", arg=first)
        if tab:
            page.wait_for_timeout(500)
            page.keyboard.press("Tab")
        if tab or seconds > 10:
            page.wait_for_function(
                "(el) => el === document.activeElement", arg=card, timeout=12_000
            )
            assert first.is_disabled()  # still waiting for the server
        page.wait_for_function(
            "(el) => !el.isConnected || !el.disabled", arg=first, timeout=30_000, polling=50
        )
        if fails:
            _wait_focus(page, discard.first, "the discard failed")
            assert first.evaluate(_FOCUSED)
        else:
            expect(discard).to_have_count(1, timeout=20_000)
            _wait_focus(page, discard.first, "the card left")
        assert page.evaluate("() => window.__other") == 0, "B took the focus before A left"


@pytest.mark.parametrize("how", ["wheel", "key"])
def test_who_scrolls_while_the_server_works_keeps_their_place(
    chats_page,  # noqa: ANN001
    app_server: str,
    how: str,
) -> None:
    """The focus goes back to A's «Descartar» without taking the page back to it."""
    from .test_planner_own_upload import _seed_ready_piece

    page = chats_page
    page.set_viewport_size({"width": 1280, "height": 500})
    _seed_pieces(page)
    for _ in range(6):
        _seed_ready_piece(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    page.goto(app_server + "/aprobados")
    discard = _visible(page, "Descartar")
    expect(discard).to_have_count(8, timeout=60_000)
    page.wait_for_timeout(1_500)
    first = discard.first.element_handle()
    scrolled = "() => document.querySelector('main.q-panel').scrollTop"
    with _slow_discard(page._qualify_e2e_tenant_id, 6, fails=True):
        _press(page, discard.first)
        page.get_by_role("alertdialog").get_by_role("button", name="Sí, descartar").focus()
        page.keyboard.press("Enter")
        page.wait_for_function("(el) => el.disabled", arg=first)
        page.wait_for_timeout(500)
        start = page.evaluate(scrolled)
        page.mouse.move(760, 350)
        page.mouse.wheel(0, 2_000)
        page.wait_for_timeout(600)
        if how == "key":
            # Tab asks to move, so A comes back into view; from there the keys scroll away
            page.keyboard.press("Tab")
            page.wait_for_timeout(600)
            assert page.evaluate("() => document.activeElement.matches('.q-gcard')")
            assert abs(page.evaluate(scrolled) - start) < 500, "Tab did not bring A into view"
            page.keyboard.press("End")
            page.wait_for_timeout(600)
        away = page.evaluate(scrolled)
        assert away > start + 400 and first.is_disabled()
        page.wait_for_function("(el) => !el.disabled", arg=first, timeout=30_000)
        _wait_focus(page, discard.first, "the discard failed")
        assert abs(page.evaluate(scrolled) - away) <= 1


def test_a_busy_card_drawn_again_is_still_the_opener(page) -> None:  # noqa: ANN001
    """New nodes and a button without id, on a bare page with the script alone."""
    from Qualify.ui.window_focus import WINDOW_FOCUS

    card = '<div class="card"><h3>{0}</h3><button data-n="{0}" {1}>Descartar</button></div>'
    page.set_content(f"<main><h1>Aprobados</h1>{card.format('A', '')}{card.format('B', '')}</main>")
    page.evaluate(f"() => {{ {WINDOW_FOCUS} }}")
    page.locator("[data-n=A]").focus()
    page.evaluate(
        """() => { const w = document.createElement('div'); w.setAttribute('role', 'dialog');
          w.innerHTML = '<button>Sí</button>'; document.body.append(w);
          w.firstChild.focus(); }"""
    )
    page.wait_for_timeout(200)
    page.evaluate(
        """(html) => { document.querySelector('.card').outerHTML = html;
          document.querySelector('[role=dialog]').remove(); }""",
        card.format("A", "disabled"),
    )
    page.wait_for_timeout(2_000)
    assert page.evaluate("() => document.activeElement === document.body"), page.evaluate(_WHERE)
    page.evaluate("() => { document.querySelector('[data-n=A]').disabled = false; }")
    page.wait_for_function("() => document.activeElement.dataset.n === 'A'", timeout=3_000)


def test_a_mouse_click_gets_no_ring(signed_up_page, app_server: str) -> None:  # noqa: ANN001
    page = signed_up_page
    page.goto(app_server + "/catalog")
    opener = _visible(page, "Agregar producto").first
    expect(opener).to_be_enabled(timeout=60_000)
    page.wait_for_timeout(1_500)
    opener.click()
    page.locator(".q-drawer").get_by_role("button", name="Cerrar", exact=True).click()
    _wait_focus(page, opener, "closed with the mouse")
    assert not opener.evaluate("(el) => el.matches(':focus-visible')")


@pytest.mark.parametrize("size", SIZES)
def test_an_opened_chat_takes_the_focus(chats_page, app_server: str, size: dict) -> None:  # noqa: ANN001
    page = chats_page
    page.set_viewport_size(size)
    _seed_comment(page)
    lost = []
    for tab, opener, title in (
        ("mensajes&filtro=todos", "Laura Gómez", "Laura Gómez"),
        ("mensajes&filtro=todos", "Camila Ríos", "Camila Ríos"),
        ("comentarios", "Ver comentarios", "Arepas de queso recién hechas"),
    ):
        page.goto(f"{app_server}/responder?tab={tab}")
        control = _visible(page, re.compile(f"^{opener}")).first
        expect(control).to_be_visible(timeout=60_000)
        page.wait_for_timeout(1_500)
        _press(page, control)
        heading = page.get_by_role("heading", name=title, exact=True).locator("visible=true").first
        expect(heading).to_be_visible(timeout=20_000)
        page.wait_for_timeout(1_500)
        if not heading.evaluate(_FOCUSED):
            lost.append(f"{opener}: {page.evaluate(_WHERE)}")
    assert not lost, "\n".join(lost)


_IN_SIGHT = """(el) => {
  const r = el.getBoundingClientRect();
  return [r.top + 1, (r.top + r.bottom) / 2].every((y) =>
    el.contains(document.elementFromPoint(r.left + 8, y)));
}"""


def test_the_title_of_a_chat_far_down_the_list_is_in_sight(chats_page, app_server: str) -> None:  # noqa: ANN001
    """Opened with the keyboard from a low row, its title is not under the page's header;
    with the mouse nothing scrolls."""
    from .chat_fixtures import seed_more_whatsapp_chats

    page = chats_page
    page.set_viewport_size(DESKTOP)
    seed_more_whatsapp_chats(
        page._qualify_e2e_tenant_id, page._qualify_e2e_chats["whatsapp_connection"], 12
    )
    for who, keyboard in (("Cliente 08", True), ("Cliente 09", False)):
        page.goto(f"{app_server}/responder?tab=mensajes&filtro=todos")
        row = page.locator(".q-conv-row", has_text=who).first
        expect(row).to_be_visible(timeout=60_000)
        page.wait_for_timeout(1_500)
        title = page.locator(".q-chat-head h2")
        if keyboard:
            _press(page, row)
            _wait_focus(page, title, who)
            assert title.evaluate(_IN_SIGHT), f"{who}: its title is covered"
            continue
        row.scroll_into_view_if_needed()
        panel = page.locator("main.q-panel")
        row.hover()
        before = panel.evaluate("(el) => el.scrollTop")
        page.mouse.down()
        page.mouse.up()
        _wait_focus(page, title, who)
        # with the chat open the page is shorter: the browser alone holds it at its new end
        now, end = panel.evaluate("(el) => [el.scrollTop, el.scrollHeight - el.clientHeight]")
        assert abs(now - min(before, end)) <= 1


def test_a_refresh_never_moves_the_focus(chats_page, app_server: str) -> None:  # noqa: ANN001
    """The list asks again every 15 s: who is writing keeps writing."""
    page = chats_page
    page.set_viewport_size(DESKTOP)
    page.goto(f"{app_server}/responder?tab=mensajes&filtro=todos")
    row = page.locator(".q-conv-row", has_text="Laura Gómez").first
    expect(row).to_be_visible(timeout=60_000)
    page.wait_for_timeout(1_500)
    row.click()
    title = page.locator(".q-chat-head h2")
    expect(title).to_be_visible(timeout=20_000)
    _wait_focus(page, title, "chat opened with the mouse")
    assert not title.evaluate("(el) => el.matches(':focus-visible')")
    field = page.locator(".q-chat-thread textarea").locator("visible=true").first
    field.click()
    page.wait_for_timeout(17_000)
    assert field.evaluate(_FOCUSED), page.evaluate(_WHERE)


_RATIOS = """() => {
  const rgb = (css) => {
    const c = document.createElement('canvas').getContext('2d');
    c.fillStyle = css; c.fillRect(0, 0, 1, 1);
    return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const lum = (css) => {
    const [r, g, b] = rgb(css).map((v) => v / 255)
      .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const el = document.activeElement;
  const box = el.closest('.rt-TextFieldRoot, .rt-TextAreaRoot') || el;
  const s = getComputedStyle(box);
  const theme = getComputedStyle(el.closest('.radix-themes'));
  const ring = lum(s.outlineColor);
  const against = (name) => {
    const other = lum(theme.getPropertyValue(name));
    return (Math.max(ring, other) + 0.05) / (Math.min(ring, other) + 0.05);
  };
  return {style: s.outlineStyle, width: parseFloat(s.outlineWidth),
          ratios: ['--color-background', '--color-panel-solid', '--gray-3', '--accent-3',
                   '--red-3', '--amber-3'].map((n) => [n, against(n)])};
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_ring_reaches_three_to_one(app_server: str, context, theme: str) -> None:  # noqa: ANN001
    page = _open_business(app_server, context, scopes=None)
    page.evaluate("(t) => localStorage.setItem('theme', t)", theme)
    page.goto(app_server + "/catalog")
    opener = _visible(page, "Agregar producto").first
    expect(opener).to_be_enabled(timeout=60_000)
    page.wait_for_timeout(1_500)
    opener.focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    button = page.evaluate(_RATIOS)
    page.keyboard.press("Enter")
    page.locator(".q-drawer").get_by_role("button", name="Sin foto por ahora").click()
    field = page.locator(".q-drawer .rt-TextFieldInput").locator("visible=true").first
    expect(field).to_be_visible()
    field.focus()
    page.wait_for_timeout(400)
    assert field.evaluate("(el) => getComputedStyle(el).outlineStyle") == "none"  # one border
    for what, seen in (("button", button), ("field", page.evaluate(_RATIOS))):
        assert seen["style"] == "solid" and seen["width"] >= 2, (what, seen)
        assert all(ratio >= 3 for _, ratio in seen["ratios"]), (what, seen)
