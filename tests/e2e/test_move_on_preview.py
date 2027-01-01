"""m-25454613 / m-25454614: what the owner sees on the editor's preview is what the final
video draws, and the texts and the logo move there with a mouse, a finger and the keyboard.

Run: `just e2e -k move_on_preview`. It uses the public sample of `/design` (the editor's own
component, no login, no files), so nothing is stored, generated or paid.

The table measures what the browser PAINTS (a `Range` over each line's letters) against the
final video's calculation, `assets/video-text-layout.js`, built from the render service's own
code: same lines, and at most 1 % of the video's width apart (the promise of
`docs/plan-mover-textos-y-marca.md`)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from .conftest import expect

_SHORT = "Hoy 2x1"
_LONG = "Este sábado almuerzo completo para toda la familia con postre y jugo natural"
_EMOJI = "Llegó el café nuevo ☕🎉"
#: No size fits it: the final video refuses it and the owner is told why.
_WORD = "Supercalifragilisticoespialidoso"

#: text, background, size, position ("" = at its place), family
_LOOKS = [
    pytest.param(text, layout, size, at, family, id=f"{name}-{layout}-{size}-{at or 'place'}")
    for name, text, layout, size, at, family in (
        ("short", _SHORT, "scrim", "medium", "", ""),
        ("short", _SHORT, "scrim", "large", "0.31,0.4", ""),
        ("short", _SHORT, "band", "small", "", ""),
        ("short", _SHORT, "band", "medium", "0.5,0.33", ""),
        ("short", _SHORT, "brand_fill", "medium", "", ""),
        ("short", _SHORT, "brand_fill", "small", "0.9,0.2", ""),
        ("short", _SHORT, "shadow", "large", "", ""),
        ("short", _SHORT, "shadow", "small", "0.05,0.95", ""),
        ("long", _LONG, "scrim", "small", "", ""),
        ("long", _LONG, "scrim", "large", "0.5,0.5", ""),
        ("long", _LONG, "band", "medium", "", ""),
        ("long", _LONG, "brand_fill", "large", "0.7,0.6", ""),
        ("long", _LONG, "shadow", "medium", "0.2,0.3", ""),
        ("emoji", _EMOJI, "brand_fill", "medium", "", ""),
        ("emoji", _EMOJI, "shadow", "large", "0.4,0.5", ""),
        ("script", _SHORT, "brand_fill", "small", "", "Pacifico"),
        ("script", _LONG, "shadow", "small", "0.5,0.4", "Pacifico"),
    )
]

#: Dresses the sample's first text and answers with what the final video would draw and what
#: the browser painted, in shares of the video's width.
_PAINT = """async ([text, layout, size, at, family]) => {
  const host = document.querySelector('[data-edit-seq-host]');
  const frame = host.querySelector('.q-edit-preview__frame');
  const el = host.querySelector('[data-seq-text="0"]');
  const words = el.querySelector('[data-vt-words]');
  words.style.fontFamily = family ? `"${family}", cursive` : '';
  words.dataset.own = words.dataset.own ?? host.getAttribute('data-vt-heading') ?? '';
  host.setAttribute('data-vt-heading', family || words.dataset.own);
  const [x, y] = at ? at.split(',') : ['', ''];
  const ink = layout === 'brand_fill' ? '#FFFFFF' : '';
  const look = {text, layout, size, x, y, place: 'middle', bg: '#0F766E', ink};
  for (const [name, value] of Object.entries(look)) el.setAttribute('data-' + name, value);
  await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));

  const lib = window.__qVideoTextLayout;
  const css = getComputedStyle(words).fontFamily;
  const m = lib.canvasMeasurer(document.createElement('canvas').getContext('2d'), {heading: css});
  const final = lib.textLayout({text, place: 'middle', layout, size, bg: '#0F766E', ink,
    position: at ? {x: Number(x), y: Number(y)} : null, headingFamily: family}, m.measure, m.ink);
  const box = frame.getBoundingClientRect();
  const share = r => [(r.left - box.left) / box.width, (r.top - box.top) / box.width,
                      r.width / box.width, r.height / box.width];
  const lines = [...el.querySelectorAll('[data-vt-line]')].map(line => {
    const range = document.createRange();
    range.selectNodeContents(line);
    return {text: line.textContent, at: share(range.getBoundingClientRect())};
  });
  const back = el.querySelector('[data-vt-backdrop]');
  const weight = getComputedStyle(words).fontWeight;
  return {final, lines, laid: el.hasAttribute('data-laid'), weight,
          back: back && share(back.getBoundingClientRect())};
}"""


@pytest.fixture(params=[pytest.param(1280, id="computer"), pytest.param(375, id="phone")])
def width(request: pytest.FixtureRequest) -> int:
    return request.param


class _Sample:
    def __init__(self, page: Any, base: str, width: int) -> None:
        self.page, self.width = page, width
        page.set_viewport_size({"width": width, "height": 812 if width < 600 else 1000})
        page.goto(f"{base}/design")
        self.host = page.locator("[data-edit-seq-host]").first
        self.frame = self.host.locator(".q-edit-preview__frame")
        expect(self.host.locator("[data-seq-text][data-laid]").first).to_be_attached(timeout=60_000)
        self.page.evaluate("document.fonts.ready")
        self.frame.scroll_into_view_if_needed()
        self.logo = self.host.locator('[data-vt-handle="logo"]')

    def box(self, locator: Any) -> tuple[float, float, float, float]:
        """x, y, width and height as shares of the video's width."""
        whole, part = self.frame.bounding_box(), locator.bounding_box()
        assert whole and part
        return tuple(
            v / whole["width"]
            for v in (
                part["x"] - whole["x"],
                part["y"] - whole["y"],
                part["width"],
                part["height"],
            )
        )  # type: ignore[return-value]

    def picture(self) -> Any:
        return self.host.locator("[data-vt-logo]")

    def middle(self) -> tuple[float, float]:
        at = self.logo.bounding_box()
        assert at
        return at["x"] + at["width"] / 2, at["y"] + at["height"] / 2

    def chosen(self) -> str:
        return self.host.get_attribute("data-vt-chosen") or ""

    def shot(self, name: str) -> None:
        if shots := os.environ.get("QUALIFY_E2E_SHOTS"):
            Path(shots).mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(Path(shots) / f"pr3-{self.width}-{name}.png"))


@pytest.fixture
def sample(app_server: str, page: Any, width: int) -> _Sample:
    return _Sample(page, app_server, width)


@pytest.fixture(scope="module")
def board(app_server: str, browser: Any, request: pytest.FixtureRequest) -> Iterator[_Sample]:
    """One page for the whole table: `/design` is the app's heaviest screen."""
    context = browser.new_context()
    yield _Sample(context.new_page(), app_server, request.param)
    context.close()


_BOTH = pytest.mark.parametrize(
    "board", [pytest.param(1280, id="computer"), pytest.param(375, id="phone")], indirect=True
)


@pytest.fixture
def finger(app_server: str, browser: Any) -> Iterator[_Sample]:
    context = browser.new_context(
        has_touch=True, is_mobile=True, viewport={"width": 375, "height": 812}
    )
    yield _Sample(context.new_page(), app_server, 375)
    context.close()


# -- the same as the final video -------------------------------------------------------------


@_BOTH
@pytest.mark.parametrize(("text", "layout", "size", "at", "family"), _LOOKS)
def test_the_preview_paints_what_the_final_video_draws(
    board: _Sample, text: str, layout: str, size: str, at: str, family: str
) -> None:
    if family:
        try:
            board.page.add_style_tag(
                url=f"https://fonts.googleapis.com/css2?family={family}&display=swap"
            )
            loaded = board.page.evaluate(f"document.fonts.load('700 40px {family}')")
        except Exception:  # noqa: BLE001 — a script face needs Google Fonts
            pytest.skip("no network for the script face")
        if not loaded:
            pytest.skip("no network for the script face")
    got = board.page.evaluate(_PAINT, [text, layout, size, at, family])
    final = got["final"]
    assert final["ok"] and got["laid"], final
    assert got["weight"] == "700"
    assert [line["text"] for line in got["lines"]] == [line["text"] for line in final["lines"]]
    for painted, drawn in zip(got["lines"], final["lines"], strict=True):
        assert abs(painted["at"][2] - drawn["w"] / 1080) <= 0.01, (painted, drawn)
        assert abs(painted["at"][0] - drawn["x"] / 1080) <= 0.01, (painted, drawn)
    if final["backdrop"]:
        for painted, name in zip(got["back"], ("x", "y", "w", "h"), strict=True):
            assert abs(painted - final["backdrop"][name] / 1080) <= 0.01, name


@_BOTH
def test_a_text_the_final_video_refuses_keeps_todays_look(board: _Sample) -> None:
    got = board.page.evaluate(_PAINT, [_WORD, "brand_fill", "medium", "", ""])
    assert got["final"] == {"ok": False, "reason": "word_too_wide"}
    assert not got["laid"] and not got["lines"]


# -- moving ------------------------------------------------------------------------------------


def test_a_mouse_moves_the_logo_and_it_stays_there(sample: _Sample) -> None:
    sample.logo.scroll_into_view_if_needed()
    x0, y0, w, h = sample.box(sample.picture())
    x, y = sample.middle()
    wide = sample.frame.bounding_box()["width"]
    mouse = sample.page.mouse
    mouse.move(x, y)
    mouse.down()
    mouse.move(x + 0.1 * wide, y + 0.1 * wide, steps=4)
    mouse.move(x + 0.3 * wide, y + 0.5 * wide, steps=8)
    expect(sample.host.locator(".q-edit-guide--safe")).to_be_visible()
    sample.shot("arrastrando")
    seen = [sample.box(sample.picture())]
    mouse.up()
    for _ in range(12):  # it neither jumps back nor flickers while the screen saves it
        seen.append(sample.box(sample.picture()))
        sample.page.wait_for_timeout(60)
    for at in seen:
        assert at[0] == pytest.approx(x0 + 0.3, abs=0.01)
        assert at[1] == pytest.approx(y0 + 0.5, abs=0.01)
        assert at[2:] == pytest.approx((w, h), abs=0.005)
    expect(sample.host).to_have_attribute("data-vt-chosen", "logo")
    expect(sample.host.locator(".q-edit-guide--safe")).to_be_hidden()
    sample.shot("movido")


def test_a_mouse_moves_the_logo_with_the_whole_page_selected(sample: _Sample) -> None:
    sample.logo.scroll_into_view_if_needed()
    x0, y0, _, _ = sample.box(sample.picture())
    sample.page.evaluate("getSelection().selectAllChildren(document.body)")
    x, y = sample.middle()
    wide = sample.frame.bounding_box()["width"]
    mouse = sample.page.mouse
    mouse.move(x, y)
    assert not sample.page.evaluate("getSelection().isCollapsed")
    mouse.down()
    mouse.move(x + 0.3 * wide, y + 0.5 * wide, steps=12)
    mouse.up()
    expect(sample.host).to_have_attribute("data-vt-chosen", "logo")
    x1, y1, _, _ = sample.box(sample.picture())
    assert (x1 - x0, y1 - y0) == pytest.approx((0.3, 0.5), abs=0.01)


def test_it_never_leaves_the_safe_zone(sample: _Sample) -> None:
    x, y = sample.middle()
    mouse = sample.page.mouse
    mouse.move(x, y)
    mouse.down()
    mouse.move(x + 20, y + 20, steps=3)
    mouse.move(3, 3, steps=5)
    mouse.up()
    left, top, _, _ = sample.box(sample.picture())
    assert left == pytest.approx(64 / 1080, abs=0.005)
    assert top == pytest.approx(270 / 1080, abs=0.005)


def test_the_keyboard_moves_it_and_the_page_stays(sample: _Sample) -> None:
    x0, y0, _, _ = sample.box(sample.picture())
    sample.logo.focus()
    before = sample.page.evaluate("scrollY + (document.querySelector('main')?.scrollTop ?? 0)")
    sample.page.keyboard.press("ArrowRight")
    sample.page.keyboard.press("Shift+ArrowDown")
    after = sample.page.evaluate("scrollY + (document.querySelector('main')?.scrollTop ?? 0)")
    assert before == after
    x1, y1, _, _ = sample.box(sample.picture())
    assert x1 - x0 == pytest.approx(0.01, abs=0.003)
    assert y1 - y0 == pytest.approx(0.05 * 1920 / 1080, abs=0.003)
    said = sample.host.locator("[data-vt-said]")
    expect(said).to_contain_text("Logo")
    expect(sample.host).to_have_attribute("data-vt-chosen", "logo")
    expect(sample.logo).to_be_focused()
    sample.page.keyboard.press("Escape")
    expect(sample.host).to_have_attribute("data-vt-chosen", "")


def test_a_finger_scrolls_until_the_logo_is_chosen_and_then_moves_it(finger: _Sample) -> None:
    logo = finger.logo
    assert logo.evaluate("el => getComputedStyle(el).touchAction") != "none"
    at = logo.bounding_box()
    assert at and at["width"] >= 43.5 and at["height"] >= 43.5
    x, y = finger.middle()
    finger.page.touchscreen.tap(x, y)
    expect(finger.host).to_have_attribute("data-vt-chosen", "logo")
    assert logo.evaluate("el => getComputedStyle(el).touchAction") == "none"
    expect(finger.host.locator(".q-edit-preview__play")).to_be_hidden()
    finger.shot("dedo-elegido")

    x0, y0, _, _ = finger.box(finger.picture())
    wide = finger.frame.bounding_box()["width"]
    touch = finger.page.context.new_cdp_session(finger.page)

    def send(kind: str, *points: tuple[float, float]) -> None:
        spots = [{"x": px, "y": py, "id": n} for n, (px, py) in enumerate(points)]
        touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": spots})

    send("touchStart", (x, y))
    for step in range(1, 9):
        send("touchMove", (x + 0.2 * wide * step / 8, y + 0.4 * wide * step / 8))
    send("touchEnd")
    finger.page.wait_for_timeout(300)
    x1, y1, _, _ = finger.box(finger.picture())
    assert (x1 - x0, y1 - y0) == pytest.approx((0.2, 0.4), abs=0.015)
    finger.shot("dedo-movido")

    # a second finger calls it off: back to where it was
    x, y = finger.middle()
    send("touchStart", (x, y))
    send("touchMove", (x - 20, y - 20))
    send("touchMove", (x - 40, y - 40))
    send("touchStart", (x - 40, y - 40), (x + 60, y + 60))
    send("touchEnd")
    finger.page.wait_for_timeout(300)
    assert finger.box(finger.picture())[:2] == pytest.approx((x1, y1), abs=0.01)
