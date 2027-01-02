"""m-25463215: `ui.choice_group` — radio `choice_card`s with one tab stop and arrow keys.

The script (`assets/choice-radio.js`) runs under `node` on a minimal DOM stub (skipped
where `node` is not installed); the screens are checked by building their components."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
import reflex as rx

from Qualify import (
    catalog_group_page,
    seasonal_ui,
    whatsapp_menu_upgrade_ui,
    whatsapp_tab_campaigns,
    whatsapp_tab_payments,
    whatsapp_tab_templates,
)
from Qualify.catalog_group_state import CatalogGroupState
from Qualify.seasonal_state import SeasonalState
from Qualify.ui import choice_card, choice_group

_SCRIPT = Path(__file__).resolve().parent.parent / "assets" / "choice-radio.js"
_NODE = shutil.which("node")
_GROUP = '"data-q-radiogroup"'

#: A radiogroup of `n` cards as the script sees it; `off` = native `disabled`, `soft` =
#: `aria-disabled`. `press(at, key)` sends a keydown from card `at`.
_STUB = """
let listener;
global.window = {};
global.document = { addEventListener: (_type, fn) => { listener = fn; } };
require(SCRIPT);
function group(n, off = [], soft = [], on = []) {
  const g = { focused: null, clicks: [], prevented: false };
  g.querySelectorAll = () => g.cards;
  g.cards = Array.from({ length: n }, (_, i) => {
    const attrs = { tabindex: i === 0 ? "0" : "-1" };
    if (soft.includes(i)) attrs["aria-disabled"] = "true";
    if (on.includes(i)) attrs["aria-checked"] = "true";
    const card = {
      disabled: off.includes(i),
      setAttribute: (k, v) => { attrs[k] = v; },
      getAttribute: (k) => attrs[k],
      focus: () => { g.focused = i; },
      click: () => { g.clicks.push(i); },
      closest: (sel) => (sel === '[role="radio"]' ? card : g),
    };
    return card;
  });
  return g;
}
function press(g, at, key, mods = {}) {
  g.focused = null; g.clicks = []; g.prevented = false;
  listener({ target: g.cards[at], key, ...mods,
    preventDefault: () => { g.prevented = true; }, stopPropagation: () => {} });
  return { focused: g.focused, clicks: g.clicks, prevented: g.prevented,
    stops: g.cards.map((c, i) => [c.getAttribute("tabindex"), i])
      .filter(([t]) => t === "0").map(([, i]) => i) };
}
"""


def _run(body: str) -> object:
    script = _STUB.replace("SCRIPT", json.dumps(str(_SCRIPT)))
    script += f"console.log(JSON.stringify((() => {{ {body} }})()));\n"
    out = subprocess.run(
        [_NODE], input=script, capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(out.stdout)


def _moved(to: int) -> dict:
    return {"focused": to, "clicks": [to], "prevented": True, "stops": [to]}


needs_node = pytest.mark.skipif(_NODE is None, reason="node is not installed")


@needs_node
@pytest.mark.parametrize(
    ("at", "key", "to"),
    [
        (0, "ArrowRight", 1),
        (0, "ArrowDown", 1),
        (1, "ArrowLeft", 0),
        (1, "ArrowUp", 0),
        (2, "ArrowDown", 0),
        (0, "ArrowUp", 2),
        (1, "Home", 0),
        (0, "End", 2),
    ],
)
def test_arrows_home_and_end_move_and_choose(at: int, key: str, to: int) -> None:
    assert _run(f"return press(group(3), {at}, {key!r});") == _moved(to)


@needs_node
def test_a_disabled_card_is_skipped_and_gets_no_tab_stop() -> None:
    assert _run("return press(group(3, [1]), 0, 'ArrowDown');") == _moved(2)
    assert _run("return press(group(3, [0]), 2, 'ArrowDown');") == _moved(1)
    assert _run("return press(group(3, [2]), 0, 'End');") == _moved(1)


@needs_node
def test_with_no_other_card_to_go_to_the_key_is_left_alone() -> None:
    got = _run(
        "const g = group(2, [1], [], [0]); return [press(g, 0, 'ArrowDown'), press(g, 0, 'End')];"
    )
    assert got == [{"focused": None, "clicks": [], "prevented": False, "stops": [0]}] * 2


@needs_node
@pytest.mark.parametrize("key", ["ArrowDown", "ArrowUp", "Home", "End"])
def test_a_single_unchosen_card_is_chosen(key: str) -> None:
    assert _run(f"return press(group(1), 0, {key!r});") == _moved(0)


@needs_node
def test_an_aria_disabled_card_takes_the_focus_and_is_not_chosen() -> None:
    got = _run("return press(group(3, [], [1]), 0, 'ArrowDown');")
    assert got == {"focused": 1, "clicks": [], "prevented": True, "stops": [1]}


@needs_node
def test_modifiers_and_other_keys_are_ignored() -> None:
    got = _run(
        "const g = group(3); return [press(g, 0, 'ArrowDown', {altKey: true}),"
        " press(g, 0, 'ArrowDown', {ctrlKey: true}), press(g, 0, 'ArrowDown', {metaKey: true}),"
        " press(g, 0, ' '), press(g, 0, 'Enter'), press(g, 0, 'Tab')];"
    )
    assert got == [{"focused": None, "clicks": [], "prevented": False, "stops": [0]}] * 6


def test_choice_group_is_a_named_radiogroup_that_mounts_the_script() -> None:
    card = choice_card(rx.text("A"), selected=True, tab_index=0)
    group = choice_group(card, aria_label="Canal", custom_attrs={"data-x": "y"})
    drawn = str(group)
    assert 'role:"radiogroup"' in drawn and '"aria-label":"Canal"' in drawn
    assert _GROUP in drawn and '"data-x":"y"' in drawn
    assert 'gap:"2"' in drawn and '["width"] : "100%"' in drawn
    mount = group.children[0]
    assert '["display"] : "none"' in str(mount)
    assert "__qChoiceRadio" in str(mount.event_triggers["on_mount"])
    assert drawn.count('role:"radio"') == 1  # the mount box is no radio

    by_id = str(choice_group(aria_labelledby="title-id"))
    assert '"aria-labelledby":"title-id"' in by_id


def test_choice_group_requires_a_name() -> None:
    with pytest.raises(ValueError):
        choice_group()


def _occasions() -> rx.Component:
    return seasonal_ui._step_occasion()


# (screen, its group's accessible name, radio cards drawn in the source)
_SCREENS: list[tuple[Callable[[], rx.Component], str, int]] = [
    (_occasions, seasonal_ui.STEP_OCCASION, 1),
    (seasonal_ui._step_how, seasonal_ui.STEP_HOW, 2),
    (whatsapp_tab_campaigns._more_options, "Qué tan rápido se envía", 3),
    (whatsapp_tab_payments._step_name, whatsapp_tab_payments.WHEN_LABEL, 2),
    (whatsapp_tab_templates._step_kind, whatsapp_tab_templates.STEP_TITLES[0], 2),
    (whatsapp_tab_templates._step_buttons, whatsapp_tab_templates.STEP_TITLES[2], 4),
    (
        whatsapp_menu_upgrade_ui._modes,
        whatsapp_menu_upgrade_ui.vm.TITLES[whatsapp_menu_upgrade_ui.vm.STEP_MODE],
        2,
    ),
    (catalog_group_page._put_sheet, catalog_group_page.PUT_IN, 2),
]


@pytest.mark.parametrize(("screen", "name", "cards"), _SCREENS)
def test_the_screens_group_is_named_and_every_card_sets_its_tab_index(
    screen: Callable[[], rx.Component], name: str, cards: int
) -> None:
    drawn = str(screen())
    assert drawn.count(_GROUP) == 1
    group = drawn[drawn.index('"aria-label":' + json.dumps(name)) :]
    assert _GROUP in group[:300]
    radios = group.count('role:"radio",')
    assert radios >= cards
    # a drawer's title has its own `tabIndex:-1` (`ui.primitives.drawer`), not a card's
    assert group.count("tabIndex:") - group.count("tabIndex:-1}") == radios


def test_neighbours_that_must_not_choose_with_the_arrows_are_left_alone() -> None:
    # the audience group overwrites the scope; the payment shortcuts overwrite the name
    audience = str(whatsapp_tab_campaigns._step_audience())
    at = audience.index('"aria-label":' + json.dumps("A quién"))
    assert "data-q-radiogroup" not in audience[at - 100 : at + 200]

    name = str(whatsapp_tab_payments._step_name())
    at = name.index('"aria-label":' + json.dumps(whatsapp_tab_payments.STEP_TITLES[0]))
    assert "data-q-radiogroup" not in name[at - 100 : at + 200]


@pytest.mark.parametrize(("chosen", "listed"), [("a", True), ("b", False), ("", False)])
def test_the_seasonal_and_catalog_fallbacks(chosen: str, listed: bool) -> None:
    seasonal = SeasonalState(_reflex_internal_init=True)
    seasonal.occasions = [seasonal_ui.OccasionVM(key="a", label="A")]
    seasonal.occasion_key = chosen
    assert seasonal.occasion_listed is listed

    catalog = CatalogGroupState(_reflex_internal_init=True)
    catalog.categories = ["a"]
    catalog.sheet_choice = chosen
    assert catalog.sheet_listed is listed
    catalog.sheet_choice = catalog_group_page.NEW_CHOICE
    assert catalog.sheet_listed
