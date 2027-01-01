"""m-25463198: `assets/rank-drag.js` swallows the one click that follows an armed press.

Runs the script in Node against a small document model, so CI pins the guard;
`test_rank_drag_click_browser.py` shows what the browser does with it."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
ASSET = Path(__file__).resolve().parents[1] / "assets" / "rank-drag.js"
DOM = r"""
const assert = require('node:assert/strict');
const listeners = [], timers = new Map();
let nextTimer = 0;
global.window = global;
global.setTimeout = (fn, ms) => { timers.set(++nextTimer, {fn, ms}); return nextTimer; };
global.clearTimeout = id => timers.delete(id);
const run = ms => [...timers].forEach(([id, t]) => {
  if (t.ms === ms) { timers.delete(id); t.fn(); } });
global.scrollX = global.scrollY = 0;
const emit = (type, event) => listeners
  .filter(l => l.type === type).forEach(l => l.fn(event));
const card = {
  classList: {add() {}, remove() {}}, style: {}, offsetWidth: 0,
  getAttribute: name => name === 'data-profile-url' ? null : 'a',
  closest: () => null, dispatchEvent() {},
  getBoundingClientRect: () => ({left: 0, top: 0, right: 10, bottom: 10}),
};
global.document = {
  body: {setAttribute() {}, removeAttribute() {}},
  querySelectorAll: () => [card],
  addEventListener(type, fn) { listeners.push({type, fn}); },
  removeEventListener(type, fn) {
    const i = listeners.findIndex(l => l.type === type && l.fn === fn);
    if (i >= 0) listeners.splice(i, 1);
  },
};
const target = {closest: selector => selector === '.q-rank-card' ? card : null};
const down = () => emit('pointerdown',
  {pointerId: 1, button: 0, clientX: 0, clientY: 0, target});
const up = (type = 'pointerup') => emit(type, {type, pointerId: 1});
const eaten = (detail = 1) => {
  let stopped = false, prevented = false;
  emit('click', {detail, preventDefault() { prevented = true; },
    stopPropagation() { stopped = true; }});
  assert.equal(stopped, prevented);
  return prevented;
};
const press = () => { down(); run(320); up(); run(420); };
"""


def _run(script: str) -> None:
    if NODE is None:
        pytest.skip("the JavaScript runtime is unavailable")
    result = subprocess.run(
        [NODE],
        input=DOM + ASSET.read_text(encoding="utf-8") + script,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_one_click_is_swallowed_after_an_armed_press() -> None:
    _run("press(); assert.equal(eaten(), true); assert.equal(eaten(), false);")


def test_a_quick_tap_or_a_cancelled_press_keeps_its_click() -> None:
    _run("""
down(); up(); assert.equal(eaten(), false);
down(); run(320); up('pointercancel'); run(420); assert.equal(eaten(), false);
""")


def test_the_keyboard_and_any_later_click_pass() -> None:
    _run("""
press(); assert.equal(eaten(0), false);
press(); run(300); assert.equal(eaten(), false);  // no click came: the guard left
press(); down(); assert.equal(eaten(), false);    // a new press
""")
