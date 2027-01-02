"""m-25434833: what a menu draft has that the published version has not. The draft may be half
written."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any

import pytest

from qualify_api.whatsapp.menus.diff import MenuDiff, menu_diff
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU

LIVE = BIANKI_DEMO_MENU.model_dump(mode="json")
START = LIVE["start_node"]
_OPTIONS = next(i for i, n in LIVE["nodes"].items() if n["kind"] == "buttons")
_TEXT = next(i for i, n in LIVE["nodes"].items() if n["kind"] == "text")


def _diff(change: Callable[[dict[str, Any]], object]) -> MenuDiff:
    now = deepcopy(LIVE)
    change(now)
    return menu_diff(LIVE, now)


def test_the_same_menu_has_no_difference() -> None:
    assert menu_diff(LIVE, deepcopy(LIVE)).same


def test_neither_order_of_keys_nor_defaults_nor_empty_texts_count() -> None:
    short = BIANKI_DEMO_MENU.model_dump(mode="json", exclude_defaults=True)
    for raw, step in short["nodes"].items():
        step |= {"kind": LIVE["nodes"][raw]["kind"], "title": step.get("title") or ""}
        short["nodes"][raw] = dict(reversed(step.items()))
    short["nodes"] = dict(reversed(short["nodes"].items()))
    short["nodes"][_TEXT]["body"] += "  "
    short["entry"]["keywords"] = {
        f" {word.upper()}": to for word, to in reversed(short["entry"]["keywords"].items())
    }
    assert menu_diff(LIVE, short).same and menu_diff(short, LIVE).same


def test_a_new_step() -> None:
    diff = _diff(lambda d: d["nodes"].update(nuevo={"kind": "text", "body": ""}))
    assert diff == MenuDiff(added=frozenset({"nuevo"})) and diff.steps == 1 and not diff.same


@pytest.mark.parametrize("body", ["Otro texto", ""])
def test_another_text_also_half_written(body: str) -> None:
    diff = _diff(lambda d: d["nodes"][_TEXT].update(body=body))
    assert diff == MenuDiff(changed=frozenset({_TEXT}))


@pytest.mark.parametrize("change", [{"label": "Otro"}, {"next": _TEXT}, {"next": ""}])
def test_another_option(change: dict[str, str]) -> None:
    diff = _diff(lambda d: d["nodes"][_OPTIONS]["options"][0].update(change))
    assert diff == MenuDiff(changed=frozenset({_OPTIONS}))


def test_the_order_of_the_options_is_what_the_customer_sees() -> None:
    diff = _diff(lambda d: d["nodes"][_OPTIONS]["options"].reverse())
    assert diff.changed == {_OPTIONS}


def test_a_step_that_was_removed() -> None:
    """What led to it still names it: that step is the same until it leads elsewhere."""
    diff = _diff(lambda d: d["nodes"].pop(_TEXT))
    assert diff == MenuDiff(removed=frozenset({_TEXT})) and diff.steps == 1


@pytest.mark.parametrize("change", [{"welcome": "Otro saludo"}, {"on_first_message": False}])
def test_another_start(change: dict[str, Any]) -> None:
    assert _diff(lambda d: d["entry"].update(change)) == MenuDiff(start=True)
    assert _diff(lambda d: d.update(start_node=_TEXT)) == MenuDiff(start=True)


def test_each_way_in_says_the_steps_it_is_about() -> None:
    assert _diff(lambda d: d["entry"]["keywords"].update(nueva=_TEXT)) == MenuDiff(
        ways={"keywords": frozenset({_TEXT})}
    )
    word, led = next(iter(LIVE["entry"]["keywords"].items()))
    other = next(i for i in LIVE["nodes"] if i != led)
    moved = _diff(lambda d: d["entry"]["keywords"].update({word: other}))
    assert moved.ways == {"keywords": {led, other}}
    gone = _diff(lambda d: d["entry"]["keywords"].pop(word))
    assert gone.ways == {"keywords": {led}}
    asked = [{"text": "¿Abren hoy?", "node": _TEXT}, {"text": "¿Dónde están?", "node": START}]
    before = deepcopy(LIVE)
    before["entry"]["ice_breakers"] = asked
    now = deepcopy(before)
    now["entry"]["ice_breakers"][0]["text"] = "¿Abren los lunes?"
    assert menu_diff(before, now).ways == {"ice_breakers": {_TEXT}}
    now["entry"]["ice_breakers"] = asked[::-1]
    assert menu_diff(before, now).ways == {"ice_breakers": frozenset()}


def test_a_way_in_half_written_does_not_make_the_others_differ() -> None:
    def half(d: dict[str, Any]) -> None:
        d["entry"]["commands"] = [{"name": "", "hint": "", "node": ""}]
        d["entry"]["keywords"] = {f"{w} ": to for w, to in d["entry"]["keywords"].items()}

    diff = _diff(half)
    assert diff.ways.keys() == {"commands"} and not diff.start


def test_something_else_of_the_menu_is_not_silent() -> None:
    assert _diff(lambda d: d.update(version=2)) == MenuDiff(other=True)
    assert _diff(lambda d: d["entry"].update(nuevo=True)) == MenuDiff(other=True)
    missing = {k: v for k, v in LIVE.items() if k != "version"}
    assert menu_diff(LIVE, missing).same
