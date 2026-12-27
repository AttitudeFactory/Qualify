"""White text on a filled green or red surface reaches 4.5:1 in both themes (m-25418608).

Pure text and arithmetic, no Reflex import. The step numbers come from the CSS itself; only
Radix's own colours are written here (@radix-ui/themes 3.3.0 `tokens/colors/`, sRGB).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

_APP_ROOT = Path(__file__).resolve().parent
_ASSETS = _APP_ROOT.parent / "assets"
_THEMES = ("light", "dark")
_STEPS = (7, 8, 9, 10, 11, 12)

_RADIX = {
    "light": {
        "teal": "83cdc1 53b9ab 12a594 0d9b8a 008573 0d3d38",
        "tomato": "f5a898 ec8e7b e54d2e dd4425 d13415 5c271f",
        "red": "f4a9aa eb8e90 e5484d dc3e42 ce2c31 641723",
        "green": "8eceaa 5bb98b 30a46c 2b9a66 218358 193b2d",
        "grass": "94ce9a 65ba74 46a758 3e9b4f 2a7e3b 203c25",
        "blue": "8ec8f6 5eb1ef 0090ff 0588f0 0d74ce 113264",
        "violet": "c2b5f5 aa99ec 6e56cf 654dc4 6550b9 2f265f",
        "pink": "e7acd0 dd93c2 d6409f cf3897 c2298a 651249",
        "amber": "e9c162 e2a336 ffc53d ffba18 ab6400 4f3422",
        "orange": "f5ae73 ec9455 f76b15 ef5f00 cc4e00 582d1d",
        "gray": "cdced6 b9bbc6 8b8d98 80838d 60646c 1c2024",  # slate (rxconfig)
    },
    "dark": {
        "teal": "1c6961 207e73 12a594 0eb39e 0bd8b6 adf0dd",
        "tomato": "853a2d ac4d39 e54d2e ec6142 ff977d fbd3cb",
        "red": "8c333a b54548 e5484d ec5d5e ff9592 ffd1d9",
        "green": "28684a 2f7c57 30a46c 33b074 3dd68c b1f1cb",
        "grass": "366740 3e7949 46a758 53b365 71d083 c2f0c2",
        "blue": "205d9e 2870bd 0090ff 3b9eff 70b8ff c2e6ff",
        "violet": "56468b 6958ad 6e56cf 7d66d9 baa7ff e2ddfe",
        "pink": "833869 a84885 d6409f de51a8 ff8dcc fdd1ea",
        "amber": "714f19 8f6424 ffc53d ffd60a ffca16 ffe7b3",
        "orange": "7e451d a35829 f76b15 ff801f ffa057 ffe0c2",
        "gray": "43484e 5a6169 696e77 777b84 b0b4ba edeef0",
    },
}
#: The scales a button or a destructive action takes today, plus the two «ok» greens.
_BUTTON_SCALES = ("teal", "tomato", "red", "green", "grass", "gray")

#: Every rule that paints a surface under white (or contrast) text or a tick.
_SITES = {
    "qualify.css": (
        ".rt-variant-solid {",
        ".rt-variant-solid:where(:hover, :focus-visible)",
        '.rt-variant-solid[aria-busy="true"]',
        ".q-choice-card-check",
        ".q-step-dot--done {",
        ".q-step-dot--icon.q-step-dot--current",
        ".q-avatar-stack .rt-AvatarRoot {",
        ".q-campaign-mark",
    ),
    "qualify-creative.css": (
        ".q-gstate--schedulable",
        '[data-tl-pic="1"] .q-tl__speed',
        '[data-join-kind="barrido"] .q-tl__join-dot',
        ".q-tl__item[data-tl-time]::after",
    ),
    "qualify-planner.css": (
        ".q-tile--selected .q-tile-check",
        ".q-ampm--on",
        ".q-weekday--on {",
        ".q-weekday--on:hover",
        ".q-goal--on .q-goal-glyph",
        ".q-goal--on .q-goal-check",
        ".q-goal-chip--on",
        ".q-tile-add-plus {",
    ),
    "qualify-publish.css": (".q-flow-switch {", ".q-pub-tile-x:where(:hover, :focus-visible)"),
    "qualify-brand.css": (".q-swatch-remove",),
}
_FILL_VARS = {"--q-fill", "--q-fill-hover", "--q-danger-fill", "--tint-fill"}


def _rules(name: str) -> list[tuple[str, str]]:
    css = re.sub(r"/\*.*?\*/", "", (_ASSETS / name).read_text(encoding="utf-8"), flags=re.S)
    return [(" ".join(s.split()), b) for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def _declaration(theme: str, prop: str, marker: str) -> str:
    """The value of `prop` in the theme's block of the fills (`marker` picks the block)."""
    for selector, body in _rules("qualify.css"):
        if (".dark" in selector) != (theme == "dark") or marker not in selector:
            continue
        if found := re.search(rf"(?<![-\w]){prop}:\s*([^;]+);", body):
            return found[1].strip()
    raise AssertionError(f"qualify.css declares no {prop} for {theme} under {marker}")


def _rgb(theme: str, scale: str, step: int) -> tuple[float, ...]:
    colour = _RADIX[theme][scale].split()[_STEPS.index(step)]
    return tuple(int(colour[i : i + 2], 16) / 255 for i in (0, 2, 4))


def _resolve(theme: str, scale: str, value: str) -> tuple[float, ...]:
    if found := re.fullmatch(r"var\(--(?:q-)?[a-z]+-(\d+)\)", value):
        return _rgb(theme, scale, int(found[1]))
    mix = re.fullmatch(
        r"color-mix\(in srgb, var\(--(?:q-)?accent-(\d+)\) (\d+)%, var\(--accent-(\d+)\)\)", value
    )
    assert mix, f"unreadable fill: {value}"
    one, two, share = _rgb(theme, scale, int(mix[1])), _rgb(theme, scale, int(mix[3])), mix[2]
    return tuple(a * int(share) / 100 + b * (1 - int(share) / 100) for a, b in zip(one, two))


def _on_white(colour: tuple[float, ...]) -> float:
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in colour)
    return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)


@pytest.mark.parametrize("theme", _THEMES)
@pytest.mark.parametrize("scale", _BUTTON_SCALES)
def test_white_reads_on_the_fill_and_hover_only_darkens(theme: str, scale: str) -> None:
    fill, hover = (
        _resolve(theme, scale, _declaration(theme, prop, ".radix-themes"))
        for prop in ("--q-fill", "--q-fill-hover")
    )
    assert _on_white(fill) >= 4.5, f"{theme} {scale}: rest is {_on_white(fill):.2f}:1"
    assert _on_white(hover) >= _on_white(fill), f"{theme} {scale}: hover is lighter than rest"


@pytest.mark.parametrize("theme", _THEMES)
def test_white_reads_on_the_danger_and_tint_fills(theme: str) -> None:
    danger = _declaration(theme, "--q-danger-fill", ".radix-themes")
    assert _on_white(_resolve(theme, "tomato", danger)) >= 4.5
    tint_fill = _declaration(theme, "--tint-fill", "q-tint-")
    source = re.fullmatch(r"var\((--tint-[\w]+)\)", tint_fill)
    assert source, tint_fill
    tints = [(s, b) for s, b in _rules("qualify.css") if re.fullmatch(r"\.q-tint-\w+", s)]
    assert len(tints) >= 8
    for selector, body in tints:
        scale = selector.removeprefix(".q-tint-")
        value = re.search(rf"{source[1]}:\s*([^;]+);", body)
        assert value, f"{selector} declares no {source[1]}"
        ratio = _on_white(_resolve(theme, scale, value[1].strip()))
        assert ratio >= 4.5, f"{theme} {selector}: {ratio:.2f}:1"


@pytest.mark.parametrize(
    ("name", "site"), [(name, site) for name, sites in _SITES.items() for site in sites]
)
def test_filled_site_paints_a_fill_variable(name: str, site: str) -> None:
    """Each background (every gradient stop) of the site is a fill variable, never a step."""
    painted = []
    for selector, body in _rules(name):
        if site not in f"{selector} {{" or ":disabled" in selector and "aria-busy" not in site:
            continue
        painted += re.findall(
            r"(?:background(?:-color|-image)?|--segmented-control-indicator-background-color)"
            r":\s*([^;]+)",
            body,
        )
    assert painted, f"{name}: no background for {site}"
    for value in painted:
        used = set(re.findall(r"var\((--[\w-]+)", value))
        assert used and used <= _FILL_VARS, f"{name} {site}: {value.strip()}"


def test_no_rule_puts_contrast_text_on_step_9_or_10() -> None:
    offenders = []
    for path in sorted(_ASSETS.glob("*.css")):
        if path.name == "qualify-inbox.css":  # open work elsewhere (PR 1135)
            continue
        for selector, body in _rules(path.name):
            text = re.search(r"(?<![-\w])color:\s*(white|#fff\b|var\(--[a-z]+-contrast)", body)
            ground = re.search(
                r"background[-\w]*:[^;]*var\(--(?:accent|teal|tomato|red|green|grass)-(?:9|10)\b",
                body,
            ) or re.search(r"background[-\w]*:[^;]*var\(--tint\)", body)
            if text and ground:
                offenders.append(f"{path.name}: {selector}")
    assert not offenders, "White text goes on var(--q-fill): " + "; ".join(offenders)


@pytest.mark.parametrize(
    "name", ["create_gallery_page.py", "catalog_choose_page.py", "content_generator.py"]
)
def test_python_chips_paint_the_fill(name: str) -> None:
    source = (_APP_ROOT / name).read_text(encoding="utf-8")
    assert not re.search(r'background=T\.tone_color\("accent", (9|10)\)', source)
    assert 'background="var(--q-fill)"' in source


_DARK = (
    ":where(:is(.dark, .dark-theme) .radix-themes:not(.light, .light-theme), "
    ".radix-themes:is(.dark, .dark-theme))"
)
_HIGHLIGHT = (
    ".radix-themes .rt-Badge.rt-variant-solid:not(.rt-high-contrast), "
    ":is(.rt-SelectContent, .rt-BaseMenuContent).rt-variant-solid:not(.rt-high-contrast) "
    ":is(.rt-SelectItem, .rt-BaseMenuItem:not(.q-orbit-pill))[data-highlighted]"
)
_LABEL_DARK = ", ".join(
    f'[data-accent-color="{scale}"]' for scale in ("amber", "yellow", "lime", "mint", "sky")
)


@pytest.mark.parametrize(
    ("selector", "declarations"),
    [
        # who carries the fills: the theme and every element with its own scale
        (":where(.radix-themes, [data-accent-color])", ("--q-fill: var(--q-accent-11)",)),
        # an empty attribute is not a scale: there `--accent-11` is the inherited ink
        (
            ':where(.radix-themes, [data-accent-color]:not([data-accent-color=""]))',
            ("--q-accent-11: var(--accent-11)",),
        ),
        (f"{_DARK}, {_DARK} :where([data-accent-color])", ("--q-fill: var(--accent-8)",)),
        (f":where({_LABEL_DARK})", ("--q-fill: var(--accent-9)",)),
        # what Radix would otherwise paint on step 9
        (
            ".radix-themes :is(.rt-BaseCheckboxRoot, .rt-BaseRadioRoot)",
            ("--accent-indicator: var(--q-fill)",),
        ),
        (_HIGHLIGHT, ("background-color: var(--q-fill)",)),
        (".rt-BaseMenuItem[data-highlighted] .q-here-mark", ("color: inherit",)),
        (
            ".radix-themes .rt-BaseButton.rt-variant-solid.rt-high-contrast",
            ("color: var(--accent-contrast)", "filter: none"),
        ),
    ],
)
def test_the_fill_rules_keep_their_selectors(selector: str, declarations: tuple[str, ...]) -> None:
    bodies = [body for found, body in _rules("qualify.css") if found == selector]
    assert bodies, f"qualify.css lost the rule {selector}"
    for declaration in declarations:
        assert any(f"{declaration};" in body for body in bodies), f"{selector}: {declaration}"


_ITEMS = {"item", "sub_trigger", "radio_item", "checkbox_item"}
_PR_1135 = ("chat_", "responder", "conversations", "inbox")


def _call_name(func: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    return ".".join(reversed(parts))


def _is_item(name: str) -> bool:
    *owner, last = name.split(".")
    if last == "menu_item":
        return True
    owners = {"menu", "dropdown_menu", "context_menu", "select"}
    return last in _ITEMS and bool(owner) and owner[-1] in owners


def test_no_menu_or_select_item_fixes_a_text_colour() -> None:
    """A fixed colour beats the white of the highlighted option: colour the item with
    `color_scheme`, or with a class that gives way under `[data-highlighted]`."""
    fixed = []
    for path in sorted(Path(__file__).parent.rglob("*.py")):
        if path.name.startswith(("test_", *_PR_1135)):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and _is_item(_call_name(node.func))):
                continue
            for inner in ast.walk(node):
                if (isinstance(inner, ast.keyword) and inner.arg == "color") or (
                    isinstance(inner, ast.Dict)
                    and any(isinstance(k, ast.Constant) and k.value == "color" for k in inner.keys)
                ):
                    fixed.append(f"{path.name}:{node.lineno}")
    assert not fixed, fixed
