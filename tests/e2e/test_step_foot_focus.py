"""m-25463539 (WCAG 2.4.11): on a step screen neither the sticky head nor the foot covers the
control the keyboard lands on, going forward (Tab) or back (Shift+Tab). The listener lives in
`assets/glass-nav.js`. Walked in Crear and, for the other shapes of the foot, on a bare page with
the real stylesheet and script.
"""

from __future__ import annotations

import pytest

from .conftest import OBJECTS_DIR, REPO_ROOT, expect
from .style_fixtures import complete_brand, give_material, show_photos, visit

pytestmark = pytest.mark.e2e

# two frames: the listener waits one after the focus
_FRAMES = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
_FOCUSED = """() => {
  const el = document.activeElement;
  if (!el || !el.closest('main.q-panel')) return null;
  const panel = el.closest('main.q-panel');
  const r = el.getBoundingClientRect();
  const shown = (s) => [...panel.querySelectorAll(s)].filter(n => n.getClientRects().length);
  const head = Math.max(0, ...shown('.q-page-header').map(n => n.getBoundingClientRect().bottom));
  const foot = shown('.q-step-slot > *')[0]?.getBoundingClientRect();
  const name = (el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 40);
  return {
    name, scroll: panel.scrollTop,
    own: !!el.closest('.q-step-slot, .q-page-header'),
    foot: !!el.closest('.q-step-slot'),
    covered: r.top < head - 0.5 || (!!foot && r.bottom > foot.top + 0.5 && r.top < foot.bottom),
  };
}"""


def _walk(page, key: str) -> list[dict]:  # noqa: ANN001
    """Every control of the panel the key reaches, until the focus leaves the panel."""
    seen: list[dict] = []
    for _ in range(140):
        page.keyboard.press(key)
        page.evaluate(_FRAMES)
        focused = page.evaluate(_FOCUSED)
        if focused:
            seen.append(focused)
        elif seen:
            break
    return seen


def _both_ways(page) -> list[tuple[str, list[dict]]]:  # noqa: ANN001
    # Tab starts from the top of the panel, Shift+Tab from the last button of the foot
    page.evaluate(
        "() => { document.activeElement?.blur();"
        " getSelection().collapse(document.querySelector('main.q-panel'), 0); }"
    )
    forward = _walk(page, "Tab")
    page.evaluate(
        "() => [...document.querySelectorAll('.q-step-slot button')]"
        ".filter(b => b.getClientRects().length && !b.disabled).at(-1).focus()"
    )
    return [("Tab", forward), ("Shift+Tab", _walk(page, "Shift+Tab"))]


@pytest.mark.parametrize("size", [(1280, 800), (700, 800), (360, 740)], ids=["1280", "700", "360"])
def test_in_crear_no_focused_control_is_covered(
    app_server: str, signed_up_page, size: tuple[int, int]
) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant = page._qualify_e2e_tenant_id
    give_material(tenant)
    show_photos(tenant, OBJECTS_DIR)
    complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    covered = []
    for step in (2, 3):
        visit(page, f"{app_server}/create?paso={step}")
        expect(page.locator(".q-step-count").first).to_contain_text(f"Paso {step}", timeout=60_000)
        page.wait_for_timeout(1_800)  # the step's first reads redraw it, then it settles
        sound = page.get_by_role("button", name="Ahora no")
        if sound.is_visible():
            sound.click()
        for key, seen in _both_ways(page):
            body = [c for c in seen if not c["own"]]
            assert len(body) >= 5, (step, key, seen)
            covered += [(step, key, c["name"]) for c in body if c["covered"]]
    assert not covered, covered


def _bare(page, foot: str, panel_width: str = "auto", extra: str = "") -> None:  # noqa: ANN001
    """The DOM of `ui.step_frame` with its head, body and foot (`Qualify/ui/steps.py`)."""
    buttons = [f'<p><button style="height:44px">Opción {n}</button></p>' for n in range(20)]
    for at in (3, 9, 15):  # inside a card that clips
        buttons[at] = f'<div style="overflow:hidden;padding:4px">{buttons[at]}</div>'
    page.set_content(
        f'<main class="q-panel" style="height:100vh;overflow:auto;width:{panel_width}">'
        '<div class="q-step-frame">'
        '<div class="q-page-header q-step-head" style="height:120px"><button>Volver</button></div>'
        f'<div class="q-step-body q-page-body">{"".join(buttons)}{extra}'
        '<div style="height:200px"></div></div>'
        f'<div class="q-step-slot">{foot}</div></div></main>'
    )
    page.add_style_tag(path=str(REPO_ROOT / "assets" / "qualify.css"))
    page.add_style_tag(content="body { margin: 0 }")
    page.add_script_tag(path=str(REPO_ROOT / "assets" / "glass-nav.js"))


_STEP_FOOT = (
    '<div class="q-step-foot"><button class="q-step-back">Atrás</button>'
    '<p class="q-step-reason">Falta la foto.<br>Falta el texto.<br>Falta el precio.</p>'
    '<button class="q-step-later">Seguir después</button>'
    '<button class="q-step-primary">Siguiente</button></div>'
)
_DECISION_FOOT = (
    '<div class="q-step-foot q-decision-foot"><p class="q-step-reason">Usa 1 publicación.</p>'
    '<button class="q-step-primary">Aprobar</button>'
    '<div class="q-decision-actions"><button>Descartar</button><button>Editar</button></div></div>'
)
_DESKTOP, _PHONE = (1280, 800), (360, 740)


@pytest.mark.parametrize(
    ("size", "foot", "panel_width"),
    [
        pytest.param(_DESKTOP, _STEP_FOOT, "auto", id="step-foot"),
        pytest.param(_DESKTOP, _STEP_FOOT, "420px", id="stacked-in-a-narrow-panel"),
        pytest.param(_PHONE, _STEP_FOOT, "auto", id="fixed-on-a-phone"),
        pytest.param(_DESKTOP, _DECISION_FOOT, "auto", id="decision-foot"),
    ],
)
def test_the_listener_keeps_the_focus_clear(
    page,  # noqa: ANN001
    size: tuple[int, int],
    foot: str,
    panel_width: str,
) -> None:
    page.set_viewport_size({"width": size[0], "height": size[1]})
    _bare(page, foot, panel_width)
    for key, seen in _both_ways(page):
        body = [c for c in seen if not c["own"]]
        assert len(body) == 20, (key, seen)
        assert not [c["name"] for c in body if c["covered"]], key
        # among the foot's own buttons the panel stays where it is
        among = [(a, b) for a, b in zip(seen, seen[1:]) if a["foot"] and b["foot"]]
        assert all(a["scroll"] == b["scroll"] for a, b in among), (key, among)
        assert among or key == "Shift+Tab", seen


def test_a_control_taller_than_the_free_area_keeps_its_top_in_sight(page) -> None:  # noqa: ANN001
    page.set_viewport_size({"width": 1280, "height": 800})
    _bare(page, _STEP_FOOT, extra='<button id="tall" style="display:block;height:900px">Alto')
    page.locator("p button").last.focus()
    page.keyboard.press("Tab")
    page.evaluate(_FRAMES)
    top, head = page.evaluate(
        "() => [document.activeElement, document.querySelector('.q-step-head')]"
        ".map((n, i) => n.getBoundingClientRect()[i ? 'bottom' : 'top'])"
    )
    assert page.evaluate("() => document.activeElement.id") == "tall"
    assert head <= top <= head + 14, (top, head)
