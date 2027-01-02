"""Every typed toast reads at 360 px, in light and dark (design-system §5.4).

Measured in the browser: which rule wins between Sonner's sheet and ours, and which tokens
reach a toaster that sits outside the theme element, cannot be read from the CSS alone.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

_FIRE = """async kind => {
  const toast = (await import('/utils/state.js')).refs['__toast'];
  toast.dismiss();
  await new Promise(done => setTimeout(done, 700));
  toast[kind]('Aviso de prueba', {description: 'Detalle del aviso.', duration: 60000});
}"""

#: The contrast of each part's colour on the computed backgrounds up to its toast.
_MEASURE = """() => {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const pen = canvas.getContext('2d', {willReadFrequently: true});
  const rgba = css => {
    pen.clearRect(0, 0, 1, 1);
    pen.fillStyle = css;
    pen.fillRect(0, 0, 1, 1);
    const d = pen.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const over = (under, top) => under.map((v, i) => v * (1 - top[3]) + top[i] * top[3]);
  const light = rgb => {
    const [r, g, b] = rgb.map(v => {
      v /= 255;
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => {
    const [low, high] = [light(a), light(b)].sort((x, y) => x - y);
    return (high + 0.05) / (low + 0.05);
  };
  const toast = document.querySelector('[data-sonner-toast][data-removed="false"]');
  const parts = {
    title: '[data-title]',
    description: '[data-description]',
    close: '[data-close-button]',
    icon: '[data-icon] svg',
  };
  const out = {theme: toast.parentElement.dataset.sonnerTheme, kind: toast.dataset.type};
  for (const [name, selector] of Object.entries(parts)) {
    const part = toast.querySelector(selector);
    const grounds = [];
    for (let e = part; e !== toast.parentElement; e = e.parentElement) {
      grounds.unshift(rgba(getComputedStyle(e).backgroundColor));
    }
    // The worst of what can be behind the toast: a white page or a black photo.
    out[name] = Math.min(...[[255, 255, 255], [0, 0, 0]].map(behind => {
      const ground = grounds.reduce(over, behind);
      return ratio(over(ground, rgba(getComputedStyle(part).color)), ground);
    }));
  }
  return out;
}"""

_FLOORS = {"title": 4.5, "description": 4.5, "close": 4.5, "icon": 3.0}


@pytest.mark.parametrize("theme", ("light", "dark"))
def test_typed_toasts_read(signed_up_page, theme: str) -> None:  # noqa: ANN001
    page = signed_up_page
    page.set_viewport_size({"width": 360, "height": 780})
    page.evaluate("theme => localStorage.setItem('theme', theme)", theme)
    page.reload()
    page.wait_for_function("async () => !!(await import('/utils/state.js')).refs['__toast']")
    for kind in ("success", "info", "warning", "error"):
        page.evaluate(_FIRE, kind)
        page.wait_for_timeout(1_100)  # the entrance
        measured = page.evaluate(_MEASURE)
        assert (measured["theme"], measured["kind"]) == (theme, kind)
        low = {part: measured[part] for part, floor in _FLOORS.items() if measured[part] < floor}
        assert not low, f"{theme} {kind}: {low}"
