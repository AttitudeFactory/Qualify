"""m-25463198: a press `assets/rank-drag.js` armed (a long press, or a drag) must not end in
a click: on a payment row that click reaches the `<label>` of `switch_row` and flips it.

A real browser on a static page with the real script and stylesheet; no app, no server. The
rows are the shape `DragCard` + `switch_row` draw, and `drop` moves the node as the
server's re-render would.

Needs pytest-playwright, which CI does not install, so there it is skipped (the CI half is
`test_rank_drag_click.py`). Run: `uv run --no-sync --with pytest-playwright pytest <this file>`."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

pytest.importorskip("pytest_playwright")

if TYPE_CHECKING:
    from playwright.sync_api import Page

_ASSETS = Path(__file__).resolve().parents[1] / "assets"
_HOLD_MS = 500  # past the script's 320 ms long press


def _row(key: str) -> str:
    return f"""
<div class="q-rank-card" data-rank-group="g" data-rank-key="{key}">
  <label style="display:flex;min-height:44px">
    <span style="flex:1">Ofrecer {key}</span>
    <button type="button" role="switch" aria-checked="false">o</button>
  </label>
</div>"""


@pytest.fixture(params=["styled", "unstyled"])
def styled(request: pytest.FixtureRequest) -> bool:
    """Unstyled: without `.q-dragging { pointer-events: none }`, which in Chromium already
    keeps the click off the label; the script must not depend on it."""
    return request.param == "styled"


def _open(page: Page, styled: bool) -> None:
    page.set_content(f'<div id="list" style="width:320px">{"".join(map(_row, "abc"))}</div>')
    if styled:
        page.add_style_tag(path=str(_ASSETS / "qualify-brand.css"))
    page.evaluate(
        """() => {
          window.toggles = 0;
          const list = document.getElementById("list");
          // on an inner element, where React listens
          list.addEventListener("click", e => {
            if (e.target.matches("[role=switch]")) window.toggles += 1;
          });
          list.addEventListener("dragstart", e => { window.held = e.target; });
          list.addEventListener("drop", e => { e.target.after(window.held); });
        }"""
    )
    page.add_script_tag(path=str(_ASSETS / "rank-drag.js"))


def _words(page: Page, key: str) -> tuple[float, float]:
    box = page.get_by_text(f"Ofrecer {key}").bounding_box()
    assert box
    return box["x"] + 20, box["y"] + box["height"] / 2


def _order(page: Page) -> str:
    return page.evaluate(
        "() => [...document.querySelectorAll('.q-rank-card')].map(c => c.dataset.rankKey).join('')"
    )


def _press(page: Page, key: str, *, hold: int, to: str | None = None) -> None:
    page.mouse.move(*_words(page, key))
    page.mouse.down()
    page.wait_for_timeout(hold)
    if to:
        page.mouse.move(*_words(page, to), steps=8)
    page.mouse.up()
    page.wait_for_timeout(700)  # settle and spring back


def _toggles(page: Page) -> int:
    return page.evaluate("() => window.toggles")


def test_a_quick_tap_toggles_once(page: Page, styled: bool) -> None:
    _open(page, styled)
    _press(page, "a", hold=0)
    assert _toggles(page) == 1


def test_a_long_press_without_moving_does_not_toggle(page: Page, styled: bool) -> None:
    _open(page, styled)
    _press(page, "a", hold=_HOLD_MS)
    assert _toggles(page) == 0
    _press(page, "a", hold=0)  # the next click is a normal one
    assert _toggles(page) == 1


def test_a_drag_reorders_without_toggling(page: Page, styled: bool) -> None:
    _open(page, styled)
    _press(page, "a", hold=_HOLD_MS, to="b")
    assert _order(page) == "bac"
    assert _toggles(page) == 0
    _press(page, "c", hold=0)
    assert _toggles(page) == 1


def test_the_keyboard_still_toggles_right_after_a_long_press(page: Page, styled: bool) -> None:
    _open(page, styled)
    page.mouse.move(*_words(page, "a"))
    page.mouse.down()
    page.wait_for_timeout(_HOLD_MS)
    page.mouse.up()
    page.get_by_role("switch").first.press("Space")
    assert _toggles(page) == 1
