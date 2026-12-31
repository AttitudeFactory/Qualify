"""`ui.slider` (the kit's `lq-range`, m-25460982): a required name that reaches the thumb,
and every other prop handed to Radix untouched. Pure construction, offline."""

from __future__ import annotations

from pathlib import Path

import pytest
import reflex as rx

from Qualify import catalog_cut_page
from Qualify.ui import slider

_SCRIPT = Path(__file__).parent.parent / "assets" / "slider-name.js"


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
    assert '.rt-SliderRoot[aria-label] [role="slider"]' in script
    assert 'setAttribute("aria-label"' in script


def test_the_cut_line_is_still_uncontrolled_and_remounts_by_key() -> None:
    rendered = str(catalog_cut_page._timeline())
    start = rendered.index("RadixThemesSlider")
    line = rendered[start : rendered.index("RadixThemesButton", start)]
    assert "defaultValue:" in line and "key:" in line and ",value:" not in line
    assert "onValueChange" in line and "onValueCommit" in line
