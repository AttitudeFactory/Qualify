"""`ui.slider` (the kit's `lq-range`, m-25460982): a required name that reaches the thumb,
and every other prop handed to Radix untouched. Pure construction, offline."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import reflex as rx

from Qualify import catalog_cut_page
from Qualify.ui import slider

_SCRIPT = Path(__file__).parent.parent / "assets" / "slider-name.js"
_NODE = shutil.which("node")
#: A document that only knows its slider roots, and the observer the script installs.
_FAKE_DOM = """
const assert = require("assert");
const code = require("fs").readFileSync(process.argv[1], "utf8");
let roots = [], live = null;
function element(attrs, thumbs) {
  return {
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    setAttribute: (k, v) => { attrs[k] = v; },
    querySelectorAll: () => thumbs,
  };
}
const slider = (label, count) => {
  const thumbs = Array.from({ length: count }, () => element({}, []));
  return { root: element({ "aria-label": label }, thumbs), thumbs };
};
global.window = {};
global.document = { documentElement: {}, querySelectorAll: () => roots };
global.MutationObserver = class {
  constructor(run) { this.run = run; }
  observe() { live = this; }
  disconnect() { if (live === this) live = null; }
};
const run = () => eval(code);

const one = slider("uno", 1), range = slider("rango", 2);
roots = [one.root, range.root];
run();
assert.strictEqual(one.thumbs[0].getAttribute("aria-label"), "uno");
assert.strictEqual(range.thumbs[0].getAttribute("aria-label"), null);

roots = [];
live.run();
assert.strictEqual(live, null);
assert.strictEqual(window.__qSliderName, false);

const next = slider("otro", 1);
roots = [next.root];
run();
assert.strictEqual(next.thumbs[0].getAttribute("aria-label"), "otro");
assert.ok(live);
"""


def test_a_slider_cannot_be_built_without_a_name() -> None:
    with pytest.raises(TypeError):
        slider(value=[1])


def test_the_props_reach_radix_as_given() -> None:
    rendered = str(
        slider(
            aria_label="Entre formal y casual",
            value=[40],
            min=5,
            max=90,
            step=5,
            disabled=True,
            on_value_commit=rx.console_log,
        )
    )
    assert "RadixThemesSlider" in rendered and '"aria-label":"Entre formal y casual"' in rendered
    for prop in ("value:[40]", "min:5", "max:90", "step:5", "disabled:true", "onValueCommit"):
        assert prop in rendered


def test_the_name_is_copied_onto_the_element_with_the_slider_role() -> None:
    """Radix Themes gives the thumb no props, so `aria-label` stays on the root: the
    script every `slider` sends on mount puts it on `role="slider"`."""
    mounts = slider(aria_label="x").children[0]
    assert "__qSliderName" in str(mounts.event_triggers["on_mount"])
    script = _SCRIPT.read_text(encoding="utf-8")
    assert 'setAttribute("aria-label"' in script


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_observer_leaves_with_the_last_slider_and_comes_back_with_the_next() -> None:
    subprocess.run([_NODE, "-e", _FAKE_DOM, str(_SCRIPT)], check=True, timeout=30)


def test_on_a_phone_only_the_thumb_takes_the_finger() -> None:
    """The timeline's scrubber is a native input that needs taps on its whole track, so the
    rule must stay on Radix's classes."""
    css = (_SCRIPT.parent / "qualify.css").read_text(encoding="utf-8")
    pattern = r"@media \(pointer: coarse\) \{\n  \.radix-themes \.rt-Slider.*?\n\}"
    block = re.search(pattern, css, re.S)
    assert block is not None
    rules = block.group(0)
    assert "pan-y" in rules and "pointer-events: none" in rules
    assert ":not([data-disabled]) .rt-SliderThumb" in rules
    assert "q-tl__scrub" not in rules and "input" not in rules
    timeline = (Path(__file__).parent / "ui" / "timeline.py").read_text(encoding="utf-8")
    assert 'rx.el.input(\n        type="range"' in timeline


def test_the_editor_sliders_go_through_the_primitive() -> None:
    ui = Path(__file__).parent / "ui"
    for name in ("text_panel.py", "timeline.py"):
        assert "rx.slider(" not in (ui / name).read_text(encoding="utf-8")


def test_the_cut_line_is_still_uncontrolled_and_remounts_by_key() -> None:
    rendered = str(catalog_cut_page._timeline())
    start = rendered.index("RadixThemesSlider")
    line = rendered[start : rendered.index("RadixThemesButton", start)]
    assert "defaultValue:" in line and "key:" in line and ",value:" not in line
    assert "onValueChange" in line and "onValueCommit" in line
