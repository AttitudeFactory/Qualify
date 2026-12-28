"""Text reaches 4.5:1 (m-25418609, m-25434917, design-system §10.20-6): the light inks,
placeholders, the soft red ground and the «Por probar» / «Ya probada» gradients.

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
#: the inks a component takes as its accent, and the identity-only ones (`q-kind-*`, `q-tint-*`)
_SCALES = ("teal", "grass", "green", "amber", "blue")
_IDENTITY = ("cyan", "orange")
#: step 3, step a3 (RRGGBBAA, over white) and step 12, light.
_LIGHT = {
    "teal": ("e0f8f3", "00c69d1f", "0d3d38"),
    "grass": ("e9f6e9", "00970016", "203c25"),
    "green": ("e6f6eb", "00a43319", "193b2d"),
    "amber": ("fff7c2", "ffde003d", "4f3422"),
    "blue": ("e6f4fe", "008ff519", "113264"),
    "cyan": ("def7f9", "00c2d121", "0d3c48"),
    "orange": ("ffefd6", "ff9c0029", "582d1d"),
}
#: step 11 and alpha step 2, light: the red that stays as text on its lighter soft ground.
_RED = {"tomato": ("d13415", "ff200008"), "red": ("ce2c31", "ff000008")}
#: slate (the app's gray) alpha step 11, light and dark.
_PLACEHOLDER = {"light": "0007149f", "dark": "f1f7feb5"}
#: steps 8 (dark) and 11 (light) of the gradients under white text.
_TEMPERATURE = {
    "light": {
        "orange-11": "cc4e00",
        "red-11": "ce2c31",
        "crimson-11": "cb1d63",
        "sky-11": "00749e",
        "indigo-11": "3a5bc7",
    },
    "dark": {
        "orange-8": "a35829",
        "red-8": "b54548",
        "crimson-8": "b0436e",
        "sky-8": "197cae",
        "indigo-8": "435db1",
    },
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


def _over(colour: str, ground: str) -> str:
    """The alpha `colour` (RRGGBBAA) painted on the opaque `ground`, as RRGGBB."""
    top = [int(colour[i : i + 2], 16) for i in range(0, 8, 2)]
    under = [int(ground[i : i + 2], 16) for i in range(0, 6, 2)]
    alpha = top[3] / 255
    return "".join(f"{round(t * alpha + u * (1 - alpha)):02x}" for t, u in zip(top, under))


@pytest.mark.parametrize("scale", _SCALES)
def test_the_light_ink_reads_on_white_and_on_the_soft_grounds(scale: str) -> None:
    light = next(body for s, body in _rules("qualify.css") if "--teal-ink:" in body)
    for prop in (f"--{scale}-ink", f"--{scale}-ink-a"):
        assert _value(light, prop) == f"var(--{scale}-12)", prop
    soft, alpha, ink = _LIGHT[scale]
    for ground in ("ffffff", soft, alpha):
        assert _contrast(ink, ground) >= 4.5, f"{scale} on {ground}"


@pytest.mark.parametrize("scale", _IDENTITY)
def test_identity_inks_are_step_12_in_light_and_11_in_dark(scale: str) -> None:
    light, dark = _ink_blocks()
    assert _value(light, f"--{scale}-ink") == f"var(--{scale}-12)"
    assert _value(dark, f"--{scale}-ink") == f"var(--{scale}-11)"
    soft, alpha, ink = _LIGHT[scale]
    for ground in ("ffffff", soft, alpha):
        assert _contrast(ink, ground) >= 4.5, f"{scale} on {ground}"
    assert _value(_body(".radix-themes svg"), f"--{scale}-ink") == f"var(--{scale}-11)"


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
        r"(?<![-\w])(?:color|--tint-ink|--kind-ink|--dest-ink):\s*"
        r"var\(--(?:teal|grass|green|amber|blue|cyan|orange)-a?11\b"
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
    for tone, scale in (("ok", "grass"), ("warn", "amber"), ("info", "blue")):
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


def test_placeholders_take_the_alpha_step_11() -> None:
    bodies = [body for s, body in _rules("qualify.css") if "::placeholder" in s]
    assert [_value(body, "color") for body in bodies] == ["var(--gray-a11)"]
    selector = next(s for s, _ in _rules("qualify.css") if "::placeholder" in s)
    assert ":not(:disabled, :read-only)" in selector
    assert ".rt-SelectTriggerInner" in selector
    # white, and the grounds measured under a placeholder (the auth card's in dark)
    for theme, grounds in (("light", ("ffffff", "faf9f9")), ("dark", ("2b2d42", "2a2b2f"))):
        for ground in grounds:
            ink = _over(_PLACEHOLDER[theme], ground)
            assert _contrast(ink, ground) >= 4.5, f"{theme} on {ground}"


@pytest.mark.parametrize("scale", sorted(_RED))
def test_soft_red_lightens_its_ground_in_light_and_keeps_step_11(scale: str) -> None:
    soft = [
        (s, body)
        for s, body in _rules("qualify.css")
        if f'[data-accent-color="{scale}"]' in s and ".rt-variant-soft" in s
    ]
    grounds = [body for s, body in soft if "background-color" in body]
    assert [_value(body, "background-color") for body in grounds] == ["var(--accent-a2)"]
    assert all(":not(:where(:is(.dark, .dark-theme)" in s for s, _ in soft)
    assert not any(re.search(r"(?<![-\w])color:", body) for _, body in soft)
    ink, a2 = _RED[scale]
    for under in ("ffffff", "fbfbfb"):
        assert _contrast(ink, _over(a2, under)) >= 4.5, f"{scale} on {under}"


@pytest.mark.parametrize("theme", ("light", "dark"))
@pytest.mark.parametrize("token", ("--q-temp-hot", "--q-temp-cold"))
def test_white_reads_on_every_stop_of_the_temperature_gradients(theme: str, token: str) -> None:
    # the dark block outranks the light one, so it is not wrapped in `:where` as `_DARK` is
    dark = _DARK.removeprefix(":where(").removesuffix(")")
    wanted = ".radix-themes" if theme == "light" else dark
    gradient = next(
        _value(body, token) for s, body in _rules("qualify.css") if s == wanted and token in body
    )
    stops = re.findall(r"var\(--([a-z]+-\d+)\)", gradient)
    assert len(stops) == 3, gradient
    for stop in stops:
        assert _contrast("ffffff", _TEMPERATURE[theme][stop]) >= 4.5, f"{theme} {stop}"


def test_no_rule_colours_the_icons_of_a_selected_chip() -> None:
    """Their icon is painted over the fill: it must follow the label."""
    chip = re.compile(r"q-goal-chip|q-goal--on|q-choice--tag|aria-pressed")
    offenders = [
        f"{path.name}: {selector}"
        for path in sorted(_ASSETS.glob("*.css"))
        for selector, body in _rules(path.name)
        if "svg" in selector and chip.search(selector) and re.search(r"(?<![-\w])color:", body)
    ]
    assert not offenders, offenders


def test_the_blocking_list_lightens_its_red_ground_in_light() -> None:
    rules = [(s, b) for s, b in _rules("qualify-creative.css") if ".q-rv-blocking" in s]
    light = [_value(b, "background") for s, b in rules if s == ".q-rv-blocking"]
    assert light == ["var(--tomato-a2)"]
    assert all(".dark" in s for s, _ in rules if s != ".q-rv-blocking")
    ink, a2 = _RED["tomato"]
    assert _contrast(ink, _over(a2, "ffffff")) >= 4.5
