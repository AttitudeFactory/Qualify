"""Text reaches 4.5:1 (m-25418609, m-25434917, m-25453296, m-25463748, design-system §10.20-6): the light
inks, placeholders, the soft red ground, the «Por probar» / «Ya probada» gradients, the pinned
header's glass, the chosen card, hovered links, big figures and the typed toasts in light.

Pure text and arithmetic, like `test_fill_contrast_guard`, whose CSS reader it reuses. Only
Radix's own light colours are written here (@radix-ui/themes 3.3.0 `tokens/colors/`, sRGB).
"""

from __future__ import annotations

import ast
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


def _paint(rgba: str, ground: str) -> str:
    """A CSS `rgba()` painted on the opaque `ground`, as RRGGBB."""
    red, green, blue, alpha = (float(n) for n in re.findall(r"[\d.]+", rgba))
    top = "".join(f"{int(c):02x}" for c in (red, green, blue))
    return _over(f"{top}{round(alpha * 255):02x}", ground)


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


#: toast type: its scale, the step of its text, then steps 2 and 11, light.
_TOASTS = {
    "success": ("grass", 12, "f5fbf5", "2a7e3b"),
    "info": ("blue", 12, "f4faff", "0d74ce"),
    "warning": ("amber", 12, "fefbe9", "ab6400"),
    "error": ("tomato", 11, "fff8f7", _RED["tomato"][0]),
}
#: no `.radix-themes`: Sonner's toaster is outside the theme element, so it would never match.
_TOASTER = 'html [data-sonner-toaster][data-sonner-theme="light"]'


@pytest.mark.parametrize("kind", sorted(_TOASTS))
def test_a_typed_toast_reads_in_light(kind: str) -> None:
    scale, step, step_2, step_11 = _TOASTS[kind]
    assert sum(s == _TOASTER for s, _ in _rules("qualify.css")) == 1  # a later one would win
    toaster = _body(_TOASTER)
    assert _value(toaster, f"--{kind}-text") == f"var(--{scale}-{step})"
    assert _value(toaster, f"--{kind}-bg") == f"var(--{scale}-2)"
    toast = f"{_TOASTER} [data-sonner-toast]"
    assert _value(_body(f'{toast}[data-type="{kind}"]'), "--q-mark") == f"var(--{scale}-11)"
    assert _value(_body(f"{toast} [data-icon]"), "color") == "var(--q-mark, currentColor)"
    text = _LIGHT[scale][2] if step == 12 else step_11
    assert _contrast(text, step_2) >= 4.5, f"{kind} text"
    assert _contrast(step_11, step_2) >= 3, f"{kind} icon"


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
    for tone, scale in (("error", "tomato"), ("info", "blue")):
        assert str(T.figure_color(tone)) == str(rx.color(scale, 11)), tone
    for tone, scale in (("accent", "accent"), ("ok", "grass"), ("warn", "amber")):
        expected = rx.Var.create(f"var(--q-figure-{scale}, var(--{scale}-10))")
        assert str(T.figure_color(tone)) == str(expected), tone
    primitives = (_APP_ROOT / "ui/primitives.py").read_text(encoding="utf-8")
    assert "T.figure_color(tone)" in primitives
    # their figures are `stat_card`s (m-25418616), so they take its ink
    for name in ("components.py", "home_page.py", "results_page.py"):
        assert "stat_card(" in (_APP_ROOT / name).read_text(encoding="utf-8"), name


def test_figures_are_step_12_in_light_and_steps_10_or_11_in_dark() -> None:
    light, dark = _ink_blocks()
    for scale in ("accent", "grass", "amber"):
        assert f"--q-figure-{scale}: var(--{scale}-12);" in light, scale
    # unset, so `T.figure_color` falls back to its step 10
    assert "--q-figure-amber: initial;" in dark
    assert _value(dark, "--q-figure-accent") == "var(--accent-11)"
    assert _value(dark, "--q-figure-grass") == "var(--grass-11)"


@pytest.mark.parametrize(
    ("theme", "figure", "colour"),
    [
        ("light", "tomato-11", "d13415"),
        ("light", "blue-11", "0d74ce"),
        ("dark", "tomato-11", "ff977d"),
        ("dark", "blue-11", "70b8ff"),
        ("dark", "teal-11", "0bd8b6"),
        ("dark", "grass-11", "71d083"),
        ("dark", "amber-10", "ffd60a"),
    ],
)
def test_figures_read_on_the_card_and_the_tinted_glass(
    theme: str, figure: str, colour: str
) -> None:
    grounds = {"light": ("fefefe",), "dark": ("27282a", "373839")}[theme]
    for ground in grounds:
        assert _contrast(colour, ground) >= 4.5, f"{theme} {figure} on {ground}"


#: theme: the worst thing that can scroll under the pinned header (black, white),
#: then slate 11, and the gray soft badge's ground (a3) and ink (a11).
_UNDER_HEADER = {
    "light": ("000000", "60646c", "0000330f", "0007149f"),
    "dark": ("ffffff", "b0b4ba", "ddeaf814", "f1f7feb5"),
}


@pytest.mark.parametrize("theme", ("light", "dark"))
def test_the_header_glass_keeps_its_text_over_anything(theme: str) -> None:
    fills = [
        (selector, _value(body, "--q-header-fill"))
        for path in sorted(_ASSETS.glob("*.css"))
        for selector, body in _rules(path.name)
        if "--q-header-fill:" in body
    ]
    values = {".dark" in selector: value for selector, value in fills}
    assert len(fills) == 2 and values[True] == "var(--q-dialog-fill)", fills
    fill = values[theme == "dark"]
    if fill == "var(--q-dialog-fill)":
        fill = next(
            _value(body, "--q-dialog-fill")
            for selector, body in _rules("qualify.css")
            if "--q-dialog-fill:" in body and (".dark" in selector) == (theme == "dark")
        )
    under, muted, badge, badge_ink = _UNDER_HEADER[theme]
    glass = _paint(fill, under)
    assert _contrast(muted, glass) >= 4.5, f"{theme} subtitle on {glass}"
    ground = _over(badge, glass)
    assert _contrast(_over(badge_ink, ground), ground) >= 4.5, f"{theme} badge on {ground}"


def test_the_chosen_card_writes_its_muted_text_in_step_12_in_dark() -> None:
    body = _body(f"{_DARK} .q-choice-card--on")
    assert _value(body, "--gray-11") == "var(--gray-12)"
    assert _value(body, "--gray-a11") == "var(--gray-a12)"
    # the washes measured under the card's text
    for ground in ("3a5957", "304f4e", "2e4c4b"):
        assert _contrast("edeef0", ground) >= 4.5, ground


_HOVER = ".radix-themes .rt-Link"
_PLAIN = ":hover:not(.rt-BaseButton, .q-link-inherit)"
_GLASSY = ":where(.rt-variant-soft, .rt-variant-ghost, .rt-variant-outline, .rt-variant-surface)"


def test_a_hovered_link_takes_its_ink_and_sets_no_custom_property() -> None:
    """Reflex's own `rx.link` hover is step 8, under 4.5:1."""
    assert "var(--accent-8)" in str(rx.link("a", href="/")), "Reflex changed its link hover"
    assert _value(_body(_HOVER + _PLAIN), "color") == "var(--accent-a11)"
    assert _value(_body(f"{_HOVER}.rt-high-contrast{_PLAIN}"), "color") == "var(--accent-12)"
    assert _value(_body(f"{_HOVER}.q-link-inherit:hover"), "color") == "inherit"
    leaking = [
        f"{path.name}: {selector}"
        for path in sorted(_ASSETS.glob("*.css"))
        for selector, body in _rules(path.name)
        if ".rt-Link" in selector
        and ":hover" in selector
        and re.search(r"(?<![-\w])--[-\w]+:", body)
    ]
    assert not leaking, leaking
    for ink, ground in (("0d3d38", "ffffff"), ("0bd8b6", "373839")):
        assert _contrast(ink, ground) >= 4.5, f"{ink} on {ground}"


#: teal, the accent these buttons render in: what each token paints, per theme.
_TEAL = {
    "light": {
        "--accent-a11": "0d3d38",  # the ink (step 12)
        "--accent-12": "0d3d38",
        "--accent-contrast": "ffffff",
        "--accent-8": "53b9ab",
        "grounds": ("ffffff", "f9f9fb"),
        "a2": "00aa800a",
        "a3": "00c69d1f",
        "a4": "00c39633",
    },
    "dark": {
        "--accent-a11": "0afed5d6",
        "--accent-12": "adf0dd",
        "--accent-contrast": "ffffff",
        "--accent-8": "207e73",
        "grounds": ("27282a", "373839"),
        "a2": "12fbe60c",
        "a3": "00ffe61e",
        "a4": "00ffe92d",
    },
}
#: `--q-fill-hover` of teal: step 11 85 % + 12 in light, step 8 75 % + 7 in dark.
_SOLID_HOVER = {"light": "027a6a", "dark": "1f796e"}
#: variant: the ground Radix gives it under the pointer.
_HOVER_FILL = {"soft": "a4", "surface": "a2", "outline": "a2", "ghost": "a3", "solid": None}


@pytest.mark.parametrize("theme", ("light", "dark"))
@pytest.mark.parametrize("variant", sorted(_HOVER_FILL))
@pytest.mark.parametrize("loud", (False, True))
def test_a_link_drawn_as_a_button_reads_under_the_pointer(
    theme: str, variant: str, loud: bool
) -> None:
    group = ":where(.rt-variant-solid" if variant == "solid" else _GLASSY
    start = f"{_HOVER}.rt-BaseButton{'.rt-high-contrast' if loud else ''}:hover"
    bodies = [
        body
        for selector, body in _rules("qualify.css")
        if selector.startswith(start) and group in selector
    ]
    assert len(bodies) == 1, f"qualify.css lost the hover of a {variant} link button"
    token = re.fullmatch(r"var\((--[-\w]+)\)", _value(bodies[0], "color"))
    teal = _TEAL[theme]
    ink = teal[token[1]]
    for under in teal["grounds"]:
        fill = _HOVER_FILL[variant]
        ground = _SOLID_HOVER[theme] if fill is None else _over(teal[fill], under)
        text = _over(ink, ground) if len(ink) == 8 else ink
        ratio = _contrast(text, ground)
        assert ratio >= 4.5, f"{theme} {variant} high_contrast={loud}: {ratio:.2f} on {ground}"


def _is_link_hover(selector: str) -> bool:
    return ".rt-Link" in selector and ":hover" in selector and "rt-underline-auto" not in selector


def test_the_link_hover_rules_are_in_no_media_query() -> None:
    """Reflex's `:hover` is ungated: gated, ours would leave a tapped link on step 8."""
    css = re.sub(r"/\*.*?\*/", "", (_ASSETS / "qualify.css").read_text("utf-8"), flags=re.S)
    opened: list[str] = []
    seen, gated = 0, []
    for text, brace in re.findall(r"([^{}]*)([{}])", css):
        if brace == "}":
            opened.pop()
            continue
        selector = " ".join(text.split(";")[-1].split())
        if _is_link_hover(selector):
            seen += 1
            gated += [selector for outer in opened if outer.startswith("@media")]
        opened.append(selector)
    assert seen and not gated, gated


def test_the_inherited_colour_rule_comes_after_every_competing_hover() -> None:
    """Same specificity as the link-button rules: only the order makes it win."""
    hovers = [selector for selector, _ in _rules("qualify.css") if _is_link_hover(selector)]
    assert hovers[-1] == f"{_HOVER}.q-link-inherit:hover", hovers


def _call(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Call) and ast.unparse(node.func) == name


def test_a_link_that_inherits_its_colour_keeps_it_on_hover() -> None:
    offenders = []
    for path in sorted(_APP_ROOT.rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not _call(node, "rx.link"):
                continue
            kwargs = {k.arg: k.value for k in node.keywords}
            colour, classes = kwargs.get("color"), kwargs.get("class_name")
            inherits = isinstance(colour, ast.Constant) and colour.value == "inherit"
            if inherits and "q-link-inherit" not in ast.unparse(classes or ast.Constant("")):
                offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, 'Add class_name="q-link-inherit": ' + ", ".join(offenders)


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
