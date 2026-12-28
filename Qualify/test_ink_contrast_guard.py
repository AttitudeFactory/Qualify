"""Green and amber text reaches 4.5:1 in the light theme (m-25418609, design-system §10.20-6).

Pure text and arithmetic, like `test_fill_contrast_guard`, whose CSS reader it reuses. Only
Radix's own light colours are written here (@radix-ui/themes 3.3.0 `tokens/colors/`, sRGB).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import reflex as rx

from Qualify.test_fill_contrast_guard import _ASSETS, _DARK, _rules
from Qualify.ui import tokens as T

_APP_ROOT = Path(__file__).resolve().parent
_SCALES = ("teal", "grass", "green", "amber")
#: step 3, step a3 (RRGGBBAA, over white) and step 12, light.
_LIGHT = {
    "teal": ("e0f8f3", "00c69d1f", "0d3d38"),
    "grass": ("e9f6e9", "00970016", "203c25"),
    "green": ("e6f6eb", "00a43319", "193b2d"),
    "amber": ("fff7c2", "ffde003d", "4f3422"),
}


def _rgb(colour: str) -> tuple[float, ...]:
    """`colour` as sRGB; an eighth hex pair is its alpha over white."""
    channels = [int(colour[i : i + 2], 16) / 255 for i in range(0, len(colour), 2)]
    alpha = channels[3] if len(channels) == 4 else 1.0
    return tuple(c * alpha + 1 - alpha for c in channels[:3])


def _contrast(one: str, two: str) -> float:
    def luminance(colour: str) -> float:
        r, g, b = (
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in _rgb(colour)
        )
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    low, high = sorted((luminance(one), luminance(two)))
    return (high + 0.05) / (low + 0.05)


def _body(selector: str) -> str:
    bodies = [body for found, body in _rules("qualify.css") if found == selector]
    assert bodies, f"qualify.css lost the rule {selector}"
    return " ".join(bodies)


def _value(body: str, prop: str) -> str:
    found = re.search(rf"(?<![-\w]){prop}:\s*([^;]+);", body)
    assert found, f"{prop} is not declared"
    return found[1].strip()


def _ink_blocks() -> tuple[str, str]:
    """The light and the dark declarations of the inks."""
    blocks = [(s, body) for s, body in _rules("qualify.css") if "--teal-ink:" in body]
    light = next((body for s, body in blocks if s == ":where(.radix-themes)"), "")
    dark = next((body for s, body in blocks if s == _DARK), "")
    assert light and dark, "qualify.css lost the light or the dark inks"
    return light, dark


@pytest.mark.parametrize("scale", _SCALES)
def test_the_light_ink_reads_on_white_and_on_the_soft_grounds(scale: str) -> None:
    light = next(body for s, body in _rules("qualify.css") if "--teal-ink:" in body)
    for prop in (f"--{scale}-ink", f"--{scale}-ink-a"):
        assert _value(light, prop) == f"var(--{scale}-12)", prop
    soft, alpha, ink = _LIGHT[scale]
    for ground in ("ffffff", soft, alpha):
        assert _contrast(ink, ground) >= 4.5, f"{scale} on {ground}"


@pytest.mark.parametrize("scale", _SCALES)
def test_dark_keeps_step_11(scale: str) -> None:
    ink = [body for s, body in _rules("qualify.css") if s == _DARK and "--teal-ink:" in body]
    assert ink, "qualify.css lost the dark inks"
    assert _value(ink[0], f"--{scale}-ink") == f"var(--{scale}-11)"
    assert _value(ink[0], f"--{scale}-ink-a") == f"var(--{scale}-a11)"


@pytest.mark.parametrize("scale", _SCALES)
def test_text_links_buttons_badges_and_callouts_of_the_scale_take_the_ink(scale: str) -> None:
    """Radix paints them with `--accent-11`/`-a11` of whoever carries `data-accent-color`."""
    body = _body(
        f'.radix-themes[data-accent-color="{scale}"], .radix-themes [data-accent-color="{scale}"]'
    )
    assert _value(body, "--accent-11") == f"var(--{scale}-ink)"
    assert _value(body, "--accent-a11") == f"var(--{scale}-ink-a)"
    assert _value(body, "--q-accent-11") == f"var(--{scale}-11)"  # fills stay where they were
    assert _value(body, "--q-mark") == f"var(--{scale}-a11)"
    assert _value(_body(".radix-themes svg"), f"--{scale}-ink") == f"var(--{scale}-11)"


def test_icons_stay_on_step_11() -> None:
    assert _value(_body(".radix-themes svg"), "--accent-11") == "var(--q-accent-11)"
    callout = _body(".radix-themes .rt-CalloutRoot:not(.rt-high-contrast) > .rt-CalloutIcon")
    assert _value(callout, "color") == "var(--q-mark, currentColor)"


def test_no_rule_writes_text_in_a_raw_step_11() -> None:
    raw = re.compile(
        r"(?<![-\w])(?:color|--tint-ink|--kind-ink):\s*var\(--(?:teal|grass|green|amber)-a?11\b"
    )
    offenders = [
        f"{path.name}: {selector}"
        for path in sorted(_ASSETS.glob("*.css"))
        if path.name != "qualify-inbox.css"  # open work elsewhere (PR 1135)
        for selector, body in _rules(path.name)
        if raw.search(body)
    ]
    assert not offenders, "Write text in var(--<scale>-ink): " + "; ".join(offenders)


def test_nothing_else_redefines_the_text_step_of_a_component() -> None:
    """A later `--accent-11` on a badge, button or callout would undo the ink."""
    offenders = [
        f"{path.name}: {selector}"
        for path in sorted(_ASSETS.glob("*.css"))
        for selector, body in _rules(path.name)
        if re.search(r"--accent-a?11:", body)
        and not re.search(r"data-accent-color|\.radix-themes svg$", selector)
    ]
    assert not offenders, offenders


def test_python_text_tones_and_figures_use_the_ink() -> None:
    for tone, scale in (("ok", "grass"), ("warn", "amber")):
        assert str(T.tone_color(tone, 11)) == str(rx.Var.create(f"var(--{scale}-ink)")), tone
    for tone, scale in (("accent", "accent"), ("ok", "grass"), ("warn", "amber")):
        expected = rx.Var.create(f"var(--q-figure-{scale}, var(--{scale}-10))")
        assert str(T.figure_color(tone)) == str(expected), tone
    primitives = (_APP_ROOT / "ui/primitives.py").read_text(encoding="utf-8")
    assert "T.figure_color(tone)" in primitives
    # their figures are `stat_card`s (m-25418616), so they take its ink
    for name in ("components.py", "home_page.py", "results_page.py"):
        assert "stat_card(" in (_APP_ROOT / name).read_text(encoding="utf-8"), name


def test_figures_are_step_12_in_light_and_step_10_in_dark() -> None:
    light, dark = _ink_blocks()
    for scale in ("accent", "grass", "amber"):
        assert f"--q-figure-{scale}: var(--{scale}-12);" in light, scale
        # unset, so `T.figure_color` falls back to its step 10
        assert f"--q-figure-{scale}: initial;" in dark, scale


def test_an_element_with_its_own_colour_drops_the_inherited_icon_mark() -> None:
    rules = dict(_rules("qualify.css"))
    reset = ':where([data-accent-color]:not([data-accent-color=""]))'
    assert "--q-mark: initial;" in rules[reset]


def test_text_links_are_underlined_in_light_only() -> None:
    underlined = [
        selector
        for selector, body in _rules("qualify.css")
        if "text-decoration-line: underline" in body and ".rt-Link.rt-underline-auto" in selector
    ]
    assert len(underlined) == 1
    selector = underlined[0]
    assert ":not(:has(> :not(.rt-Text)), :focus-visible)" in selector
    assert ".q-underline-light" in selector
    assert ":not(:where(:is(.dark, .dark-theme)" in selector


def test_a_hovered_text_link_keeps_the_ink_in_light() -> None:
    """Reflex's own `rx.link` hover is step 8, under 2:1 on white."""
    hovered = [
        body
        for selector, body in _rules("qualify.css")
        if selector.startswith(".radix-themes .rt-Link.rt-underline-auto:hover:not(")
    ]
    assert hovered and _value(hovered[0], "color") == "var(--accent-11)"
