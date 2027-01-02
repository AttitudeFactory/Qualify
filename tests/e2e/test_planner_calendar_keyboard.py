"""m-25463540: on a computer, every publication of the Planificador's calendar is reached
with Tab, opens its panel with Enter and Space, and gets the focus back when it closes.

NEVER publishes: two attempts Instagram already accepted are seeded in the database (as in
`test_planner_minute_groups`, which owns the seed).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from .conftest import expect
from .test_planner_minute_groups import _seed, _skip_without_fake_bucket

#: Where the focus is: the calendar chip (by position), or the tag that has it.
_AT = """() => {
  const e = document.activeElement;
  const n = Array.from(document.querySelectorAll('.q-cal-chip')).indexOf(e);
  return n >= 0 ? 'chip ' + n : e.tagName + ' ' + (e.className.baseVal ?? e.className);
}"""
#: How far the page and the week's own box are scrolled.
_SCROLL = "() => [window.scrollY, document.querySelector('.q-cal').scrollTop]"
#: Scrolls the week until the top of the first `sel` is the sticky day row's top.
_UNDER_THE_DAY_ROW = """sel => {
  const top = s => document.querySelector(s).getBoundingClientRect().top;
  document.querySelector('.q-cal').scrollTop += top(sel) - top('.q-cal-head');
}"""
_CLEAR_OF_THE_DAY_ROW = """e => e.getBoundingClientRect().top
  >= document.querySelector('.q-cal-head').getBoundingClientRect().bottom"""


@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_the_keyboard_opens_a_publication_of_the_calendar(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
    key: str,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 1280, "height": 900})
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    # 20 minutes apart: two publications of their own, never folded into one chip
    _seed(
        page._qualify_e2e_tenant_id,
        page._qualify_e2e_user_id,
        [(now - timedelta(minutes=50), "IMAGE"), (now - timedelta(minutes=30), "IMAGE")],
    )
    page.goto(f"{app_server}/planner?vista=calendario")
    chips = page.locator(".q-cal-chip")
    expect(chips).to_have_count(2, timeout=60_000)
    page.wait_for_timeout(1_500)  # the page's first reads redraw it
    # the name starts with the day: «Sáb 2 ene · 9:05 a. m. · …»
    expect(chips.first).to_have_accessible_name(
        re.compile(r"^\S{3} \d{1,2} \S{3} · \d{1,2}:\d{2} [ap]\. m\. · ")
    )
    print("NAME", chips.first.get_attribute("aria-label"))

    for _ in range(80):
        page.keyboard.press("Tab")
        if page.evaluate(_AT) == "chip 0":
            break
    assert page.evaluate(_AT) == "chip 0", "Tab never reaches the publication"
    ring = chips.first.evaluate(
        "e => [getComputedStyle(e).outlineStyle, getComputedStyle(e).outlineWidth]"
    )
    assert ring == ["solid", "2px"]
    expect(page.locator(".rt-HoverCardContent")).to_have_count(1)  # the preview, as on hover
    # with the preview open: it must add no tab stop
    page.keyboard.press("Tab")
    assert page.evaluate(_AT) == "chip 1"
    # left right under the sticky day row, tabbing back brings it out from under it
    page.evaluate(_UNDER_THE_DAY_ROW, ".q-cal-chip")
    page.keyboard.press("Shift+Tab")
    assert page.evaluate(_AT) == "chip 0"
    page.wait_for_timeout(300)
    assert chips.first.evaluate(_CLEAR_OF_THE_DAY_ROW)

    before = page.evaluate(_SCROLL)
    page.keyboard.press(key)
    panel = page.get_by_role("dialog")
    expect(panel).to_contain_text("Publicación que ya salió")
    # the cell behind never opened «Programar publicación» on top of it
    page.wait_for_timeout(800)
    expect(panel).to_have_count(1)
    assert page.evaluate(_SCROLL) == before
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    expect(chips.first).to_be_focused()


def test_closing_with_the_mouse_leaves_no_preview_open(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    """The focus comes back to the publication; its preview does not."""
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 1280, "height": 900})
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    _seed(
        page._qualify_e2e_tenant_id,
        page._qualify_e2e_user_id,
        [(now - timedelta(minutes=30), "IMAGE")],
    )
    page.goto(f"{app_server}/planner?vista=calendario")
    chip = page.locator(".q-cal-chip")
    expect(chip).to_have_count(1, timeout=60_000)
    page.wait_for_timeout(1_500)  # the page's first reads redraw it
    chip.click()
    panel = page.get_by_role("dialog")
    panel.get_by_role("button", name="Cerrar").first.click()
    expect(panel).to_have_count(0)
    page.mouse.move(5, 5)
    expect(chip).to_be_focused()
    page.wait_for_timeout(800)  # past the preview's opening delay
    expect(page.locator(".rt-HoverCardContent")).to_have_count(0)


def test_tabbing_back_to_a_folded_chip_leaves_it_clear_of_the_day_row(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    """«N publicaciones» (and «+N más», the same class) never stays under the day row."""
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 1280, "height": 900})
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    _seed(
        page._qualify_e2e_tenant_id,
        page._qualify_e2e_user_id,
        [(now - timedelta(minutes=12), "IMAGE"), (now - timedelta(minutes=10), "IMAGE")],
    )
    page.goto(f"{app_server}/planner?vista=calendario")
    group = page.locator(".q-cell-group")
    expect(group).to_have_count(1, timeout=60_000)
    page.wait_for_timeout(1_500)  # the page's first reads redraw it
    group.focus()
    page.keyboard.press("Tab")
    page.evaluate(_UNDER_THE_DAY_ROW, ".q-cell-group")
    page.keyboard.press("Shift+Tab")
    expect(group).to_be_focused()
    page.wait_for_timeout(300)
    assert group.evaluate(_CLEAR_OF_THE_DAY_ROW)
