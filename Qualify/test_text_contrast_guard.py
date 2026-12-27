"""Readable text reaches 4.5:1 in both themes (m-25386971).

Pure AST and text, no Reflex import. `TEXT_MUTED` is Radix step 11 (the first text step) and
`TEXT_FAINT` is for icons, borders and lone separators only.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parent
_ASSETS = _APP_ROOT.parent / "assets"

# Radix slate, sRGB values of @radix-ui/themes 3.3.0 (`tokens/colors/slate.css`).
_SLATE = {
    "light": {1: "#fcfcfd", 2: "#f9f9fb", 3: "#f0f0f3", 11: "#60646c", 12: "#1c2024"},
    "dark": {1: "#111113", 2: "#18191b", 3: "#212225", 11: "#b0b4ba", 12: "#edeef0"},
}
# `--color-panel-solid`: white in light, gray 2 in dark.
_PANEL = {"light": "#ffffff", "dark": _SLATE["dark"][2]}

# CSS rules allowed to paint `color` with gray step 8, 9 or 10: (file, selector) -> why.
_CSS_ALLOWED: dict[tuple[str, str], str] = {
    ("qualify-creative.css", ".q-cr-ghost-head"): "icon placeholder",
    (
        "qualify-creative.css",
        ".radix-themes .rt-Button.q-dr-replicate:disabled, "
        ".radix-themes .rt-Button.q-dr-replicate[data-disabled], "
        ".radix-themes .rt-Button.q-dr-replicate:disabled:hover",
    ): "disabled control",
    ("qualify-planner.css", ".q-dest-btn:disabled"): "disabled control",
    (
        "qualify.css",
        ".radix-themes .q-step-foot .rt-Button.q-step-primary:is(:disabled, [data-disabled])",
    ): "disabled control",
    (
        "qualify.css",
        ".radix-themes :is(.rt-Button, .rt-IconButton).rt-variant-solid:is(:disabled, "
        '[data-disabled], [aria-disabled="true"])',
    ): "disabled control",
    (
        "qualify.css",
        ".radix-themes :is(.rt-Button, .rt-IconButton).q-button-off, "
        ".radix-themes :is(.rt-Button, .rt-IconButton).q-button-off:hover",
    ): "disabled control",
    ("qualify-planner.css", ".q-dest-btn:disabled svg"): "disabled control",
    ("qualify-publish.css", ".q-post-media--empty"): "icon placeholder",
    ("qualify.css", ".q-fork-arrow"): "decorative arrow",
    ("qualify.css", ".q-thumb--empty"): "icon placeholder",
    ("qualify.css", ".q-sort-handle"): "icon grip",
}
_CSS_DIM = re.compile(r"(?<![-\w])color:\s*var\(\s*--(?:gray|slate)-a?(?:8|9|10)\s*[,)]")


def _token_step(name: str) -> int:
    tree = ast.parse((_APP_ROOT / "ui" / "tokens.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == name:
            assert isinstance(node.value, ast.Call)
            scale, step = (ast.literal_eval(arg) for arg in node.value.args)
            assert scale == "gray"
            return step
    raise AssertionError(f"ui/tokens.py has no {name}")


def _luminance(colour: str) -> float:
    channels = (int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(one: str, other: str) -> float:
    low, high = sorted((_luminance(one), _luminance(other)))
    return (high + 0.05) / (low + 0.05)


def test_text_tokens_are_text_steps() -> None:
    assert _token_step("TEXT_MUTED") >= 11
    assert _token_step("TEXT_STRONG") == 12


def test_muted_text_reaches_aa_and_stays_softer_than_strong() -> None:
    muted, strong = _token_step("TEXT_MUTED"), _token_step("TEXT_STRONG")
    for theme, scale in _SLATE.items():
        for ground in (scale[1], scale[2], scale[3], _PANEL[theme]):
            ratio = _contrast(scale[muted], ground)
            assert ratio >= 4.5, f"{theme}: muted on {ground} is {ratio:.2f}:1"
            assert _contrast(scale[strong], ground) > ratio


def _is_decoration(node: ast.Call) -> bool:
    """An icon, a lone separator «·», or an `rx.center` that only holds icons."""
    func = ast.unparse(node.func)
    if func == "rx.icon":
        return True
    if func == "rx.center":
        return bool(node.args) and all(
            isinstance(a, ast.IfExp | ast.Call) and ast.unparse(a).startswith("rx.icon(")
            for a in node.args
        )
    first = node.args[0] if node.args else None
    return isinstance(first, ast.Constant) and first.value == "·"


def _faint_texts(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if not isinstance(node, ast.Call) or _is_decoration(node):
            continue
        if any(k.arg == "color" and "TEXT_FAINT" in ast.unparse(k.value) for k in node.keywords):
            found.append(f"{path.relative_to(_APP_ROOT.parent)}:{node.lineno}")
    return found


def test_readable_text_is_never_faint() -> None:
    offenders = [
        line
        for path in sorted(_APP_ROOT.rglob("*.py"))
        if not path.name.startswith("test_")
        for line in _faint_texts(path)
    ]
    assert not offenders, "Text that must be read uses T.TEXT_MUTED, not TEXT_FAINT:\n" + (
        "\n".join(offenders)
    )


def test_css_text_uses_a_text_step() -> None:
    dim: set[tuple[str, str]] = set()
    for path in sorted(_ASSETS.glob("*.css")):
        css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if _CSS_DIM.search(body):
                dim.add((path.name, " ".join(selector.split())))
    new = sorted(dim - set(_CSS_ALLOWED))
    assert not new, f"Readable text takes var(--gray-11); icons/disabled get a reason: {new}"
    assert not set(_CSS_ALLOWED) - dim, "Drop the stale entries of _CSS_ALLOWED"
