"""Static ratchet on hand-made UI debt (CONS-6, m-25418604): each page's count only goes down.

Sibling of `test_design_system_guard.py` (same page modules, pure AST, no Reflex import). That
one forbids; this one freezes what the app already has, per file, in `design_debt_caps.py`:

* **size** — `width`, `height` and their `min_`/`max_` forms given a hand-written measure (a
  number, or a string holding a length such as `"44px"` or `"min(100%, 20rem)"`), as a keyword
  of any call or inside its `style={...}` / `_hover={...}`, also through responsive values
  (list, dict, `rx.breakpoints`), `rx.cond`, `rx.match` and either branch of a conditional.
  Bare percentages, `"auto"`, zero and tokens (`T.TAP`) do not count. Each property counts once.
* **title** — `title_size=` in a call.
* **link** — `rx.link(...)` / `rx.el.a(...)` with a button as a direct positional child.

A count must equal its cap, and a cap may not rise compared with `main`.

Not detected: copies of a shared piece, a link built by another function or with the button
nested deeper, sizes in `assets/*.css`, values held in a variable, a `**{...}` spread, a
length assembled in an f-string (`f"{n}px"`), percentages.

`just architecture-guard` also runs this file on a PR combined with today's `main`, from an
exported tree with no git and only pytest: keep its imports to the standard library.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
from collections.abc import Mapping
from functools import cache
from pathlib import Path

import pytest

from .test_design_system_guard import _page_modules

_APP_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = _APP_ROOT.parent
_CAPS_PATH = "Qualify/design_debt_caps.py"
_GIT_TIMEOUT = 30

Caps = dict[str, tuple[int, int, int]]
Offences = tuple[list[int], list[int], list[int]]

_RULES = ("size", "title", "link")
_FIXES = (
    "use a token of Qualify/ui/tokens.py or a piece of Qualify/ui (a measure really needed "
    "goes there, not in the page)",
    "use ui.page_header without title_size",
    "use ui.button_link (Qualify/ui/primitives.py)",
)

_SIZE_KEYS = frozenset({"width", "height", "min_width", "min_height", "max_width", "max_height"})
# A number with a length unit. The look-behind keeps out the digits inside names (`--q-2px`)
# and the tail of a decimal.
_LENGTH = re.compile(
    r"(?<![\w.#-])-?(\d*\.?\d+)(?:px|pt|rem|em|ch|vh|vw|dvh|dvw|svh|vmin|vmax)(?!\w)"
)


def _branches(node: ast.expr) -> list[ast.expr]:
    """The values an expression may carry through: conditionals, containers and responsive
    helpers. Arithmetic and other calls are not followed (`f"{100 * x}%"` is not read)."""
    match node:
        case ast.IfExp(body=body, orelse=orelse):
            return [body, orelse]
        case ast.BoolOp(values=values) | ast.List(elts=values) | ast.Tuple(elts=values):
            return values
        case ast.Dict(values=values):
            return values
        case ast.Call(func=ast.Attribute(value=ast.Name(id="rx"), attr="cond")):
            return node.args[1:]  # the first argument is the condition
        case ast.Call(func=ast.Attribute(value=ast.Name(id="rx"), attr="match")):
            # Subject, then (key, ..., value) cases and the default.
            return [
                case.elts[-1] if isinstance(case, ast.Tuple) else case for case in node.args[1:]
            ]
        case ast.Call(func=ast.Attribute(value=ast.Name(id="rx"), attr="breakpoints")):
            return [*node.args, *(keyword.value for keyword in node.keywords)]
    return []


def _is_measure(node: ast.expr) -> bool:
    """Whether a size value is written by hand."""
    match node:
        case ast.Constant(value=bool()):
            return False
        case ast.Constant(value=int() | float() as number):
            return number != 0
        case ast.Constant(value=str() as text):
            return any(float(found) != 0 for found in _LENGTH.findall(text))
        case ast.JoinedStr(values=parts):
            text = "".join(p.value if isinstance(p, ast.Constant) else "_" for p in parts)
            return _is_measure(ast.Constant(text))
    return any(map(_is_measure, _branches(node)))


def _style_measures(node: ast.expr) -> list[int]:
    """Lines of the hand-written sizes in a style dict, nested selectors included."""
    if not isinstance(node, ast.Dict):
        return [line for branch in _branches(node) for line in _style_measures(branch)]
    lines: list[int] = []
    for key, value in zip(node.keys, node.values):
        name = key.value if isinstance(key, ast.Constant) else None
        if isinstance(name, str):  # `minHeight` and `min-height` are `min_height`
            name = re.sub(r"(?<=[a-z])(?=[A-Z])|-", "_", name).lower()
        if name in _SIZE_KEYS:
            if _is_measure(value):
                lines.append(value.lineno)
        else:
            lines += _style_measures(value)
    return lines


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else ""


def _is_button(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    name = _dotted(node.func)
    return name in {"rx.button", "rx.icon_button", "rx.el.button", "button_link", "ui.button_link"}


def _offences(source: str) -> Offences:
    """The lines of each rule's offences, in `_RULES` order."""
    sizes: list[int] = []
    titles: list[int] = []
    links: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg in _SIZE_KEYS and _is_measure(keyword.value):
                sizes.append(keyword.value.lineno)
            elif keyword.arg == "style" or (keyword.arg or "").startswith("_"):
                # `_hover={...}` and the other pseudo-props are style dicts too.
                sizes += _style_measures(keyword.value)
            elif keyword.arg == "title_size":
                titles.append(keyword.value.lineno)
        if _dotted(node.func) in {"rx.link", "rx.el.a"} and any(map(_is_button, node.args)):
            links.append(node.lineno)
    return sorted(sizes), sorted(titles), sorted(links)


@cache
def _app_offences() -> dict[str, Offences]:
    return {path.name: _offences(path.read_text(encoding="utf-8")) for path in _page_modules()}


def _parse_caps(source: str) -> Caps:
    """The `CAPS` literal of the caps file, read without importing it (also `main`'s copy)."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.AnnAssign) and _dotted(node.target) == "CAPS" and node.value:
            return ast.literal_eval(node.value)
    raise ValueError(f"{_CAPS_PATH} has no `CAPS: ... = {{...}}`")


def _head_caps() -> Caps:
    return _parse_caps((_REPO_ROOT / _CAPS_PATH).read_text(encoding="utf-8"))


def _cap_problems(caps: Caps, offences: Mapping[str, Offences]) -> list[str]:
    """What is wrong between the caps and the pages as they are now."""
    problems: list[str] = []
    for name in sorted(set(caps) | set(offences)):
        if name not in offences:
            problems.append(f"{name}: no such page module, remove its line from {_CAPS_PATH}")
            continue
        found = offences[name]
        cap = caps.get(name, (0, 0, 0))
        if name in caps and not any(map(len, found)):
            problems.append(f"{name}: already clean, remove its line from {_CAPS_PATH}")
            continue
        for rule, fix, lines, limit in zip(_RULES, _FIXES, found, cap, strict=True):
            if len(lines) > limit:
                where = ", ".join(f"Qualify/{name}:{line}" for line in lines)
                problems.append(f"{name}: {rule} {len(lines)} > cap {limit} -> {fix}: {where}")
            elif len(lines) < limit:
                problems.append(f"{name}: {rule} — lower the cap to {len(lines)}")
    return problems


def _rises(base: Caps, base_files: set[str], head: Caps) -> list[str]:
    """Caps that grew against `main`. A file `main` does not have (split, renamed) may bring
    debt with it, as long as that rule's total over all files does not grow."""
    problems: list[str] = []
    for index, rule in enumerate(_RULES):
        brought = []
        for name, cap in sorted(head.items()):
            if name not in base_files:
                if cap[index]:
                    brought.append(name)
                continue
            before = base.get(name, (0, 0, 0))[index]
            if cap[index] > before:
                problems.append(f"{name}: {rule} cap rose from {before} to {cap[index]}")
        before = sum(cap[index] for cap in base.values())
        after = sum(cap[index] for cap in head.values())
        if brought and after > before:
            problems.append(
                f"new {', '.join(brought)}: total {rule} debt rose from {before} to {after}"
            )
    return problems


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=_GIT_TIMEOUT,
    ).stdout


def _main_caps() -> tuple[Caps, set[str]] | None:
    """`main`'s caps and page files, or None while `main` has no caps file."""
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        # HEAD is the merge commit: its first parent is the `main` it was merged with.
        ref = "HEAD^1"
    else:
        ref = _git("merge-base", "origin/main", "HEAD").strip()
    if not _git("ls-tree", "--name-only", ref, "--", _CAPS_PATH).strip():
        return None
    listed = _git("ls-tree", "--name-only", ref, "--", "Qualify/").splitlines()
    return _parse_caps(_git("show", f"{ref}:{_CAPS_PATH}")), {Path(p).name for p in listed}


def test_every_page_is_exactly_at_its_cap() -> None:
    problems = _cap_problems(_head_caps(), _app_offences())
    assert not problems, "Hand-made UI debt:\n" + "\n".join(problems)


def test_caps_are_sorted_one_line_per_file() -> None:
    source = (_REPO_ROOT / _CAPS_PATH).read_text(encoding="utf-8")
    names = re.findall(r'^    "([^"]+)": \(\d+, \d+, \d+\),$', source, re.MULTILINE)
    assert names == sorted(set(names)), "keep the lines sorted and without repeats"
    assert set(names) == set(_parse_caps(source)), 'write one `"file.py": (a, b, c),` per line'


def test_caps_do_not_rise_against_main() -> None:
    try:
        main = _main_caps()
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", None) or error
        if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
            pytest.fail(f"cannot read main's caps (is the checkout's fetch-depth 2?): {detail}")
        pytest.skip(f"no git or no origin/main to compare with: {detail}")
    if main is None:
        return
    problems = _rises(*main, _head_caps())
    assert not problems, "Caps only go down:\n" + "\n".join(problems)


@pytest.mark.parametrize(
    "call",
    [
        'rx.box(width="44px")',
        "rx.image(height=200)",
        'ui.drawer(max_width="34rem")',
        'helper(min_height="2.75rem")',
        'rx.box(width="calc(100% - 2rem)")',
        'rx.box(width="min(15rem, 60vw)")',
        'rx.box(height="var(--q-thumb, 9.5rem)")',
        'rx.box(width=["100%", "20rem"])',
        'rx.box(width={"base": "100%", "md": "20rem"})',
        'rx.box(width=rx.breakpoints(initial="100%", sm="20rem"))',
        'rx.box(width=rx.cond(open, "20rem", "100%"))',
        'rx.box(width="100%" if wide else "3ch")',
        'rx.box(width=rx.match(kind, ("a", "1rem"), "auto"))',
        'rx.box(width=f"calc({x} - 2rem)")',
        'rx.box(style={"min-height": "44px"})',
        'rx.box(style={"minHeight": "44px"})',
        'rx.box(style={"& img": {"width": "56px"}})',
        'rx.box(style=rx.cond(open, {"width": "20rem"}, {}))',
        'rx.box(style=rx.match(kind, ("a", {"width": "1rem"}), {}))',
        'rx.box(style={"width": "1rem"} if wide else {})',
        'rx.box(style=extra or {"width": "1rem"})',
        'rx.box(_hover={"width": "20rem"})',
        'rx.box(width="50dvw")',
        'rx.box(width="10vmin")',
        'rx.box(height="10vmax")',
        'rx.box(height="12pt")',
    ],
)
def test_size_detector_sees(call: str) -> None:
    assert len(_offences(call)[0]) == 1


@pytest.mark.parametrize(
    "call",
    [
        'rx.box(width="100%")',
        'rx.box(width="auto", height="fit-content")',
        'rx.box(min_width="0", min_height=0, max_width="0px")',
        "rx.box(min_height=T.TAP, width=size)",
        'rx.box(width=f"{100 * part / total:.3f}%")',
        'rx.box(width=f"{n}px")',
        'rx.box(width=rx.cond(x == "2px", "100%", "auto"))',
        'rx.box(width=rx.match(kind, ("1rem", "auto"), "100%"))',
        'rx.box(padding="2rem", style={"gap": "8px"})',
        'trim(width=trim["width"])',
    ],
)
def test_size_detector_ignores(call: str) -> None:
    assert _offences(call) == ([], [], [])


def test_each_size_property_counts_once() -> None:
    source = 'rx.box(width=["1rem", "2rem"], style={"height": "3px", "max_width": "4px"})'
    assert len(_offences(source)[0]) == 3


def test_title_detector() -> None:
    assert _offences('ui.page_header("Hola", title_size="8")')[1] == [1]
    assert _offences('ui.page_header("Hola", size="8")')[1] == []
    assert _offences('def page_header(title_size: str = "6"): ...')[1] == []


@pytest.mark.parametrize(
    "call",
    [
        'rx.link(rx.button("a"), href="/")',
        'rx.link(rx.icon_button("x"), href="/")',
        'rx.link(rx.el.button("a"), href="/")',
        'rx.el.a(rx.button("a"), href="/")',
        'rx.link(ui.button_link("a", href="/"), href="/")',
        'rx.link(button_link("a", href="/"), href="/")',
    ],
)
def test_link_detector_sees(call: str) -> None:
    assert _offences(call)[2] == [1]


@pytest.mark.parametrize(
    "call",
    [
        'rx.link("a", href="/")',
        'ui.button_link("a", href="/")',
        'rx.link(rx.box(rx.button("a")), href="/")',
        'rx.link(my_button("a"), href="/")',
        'rx.box(rx.button("a"))',
    ],
)
def test_link_detector_ignores(call: str) -> None:
    assert _offences(call)[2] == []


def test_cap_problems() -> None:
    offences: dict[str, Offences] = {
        "a.py": ([3, 9], [], []),
        "b.py": ([], [], []),
        "c.py": ([], [], [5]),
    }
    exact: Caps = {"a.py": (2, 0, 0), "c.py": (0, 0, 1)}
    assert _cap_problems(exact, offences) == []
    (above,) = _cap_problems({**exact, "a.py": (1, 0, 0)}, offences)
    assert "Qualify/a.py:3, Qualify/a.py:9" in above and "tokens.py" in above
    (unlisted,) = _cap_problems({"a.py": (2, 0, 0)}, offences)
    assert "Qualify/c.py:5" in unlisted and "button_link" in unlisted
    (below,) = _cap_problems({**exact, "a.py": (3, 0, 0)}, offences)
    assert "lower the cap to 2" in below
    (clean,) = _cap_problems({**exact, "b.py": (1, 0, 0)}, offences)
    assert "already clean" in clean
    (gone,) = _cap_problems({**exact, "z.py": (1, 0, 0)}, offences)
    assert "no such page module" in gone


def test_caps_rise_and_fall() -> None:
    base: Caps = {"a.py": (3, 1, 0)}
    files = {"a.py", "clean.py"}
    assert _rises(base, files, base) == []
    assert _rises(base, files, {"a.py": (2, 0, 0)}) == []
    assert len(_rises(base, files, {"a.py": (4, 1, 0)})) == 1
    # A page `main` already has, clean until now, may not take debt, even moved there.
    assert len(_rises(base, files, {"a.py": (2, 1, 0), "clean.py": (1, 0, 0)})) == 1


def test_caps_of_new_files_and_moved_debt() -> None:
    base: Caps = {"a.py": (3, 1, 0)}
    files = {"a.py"}
    assert _rises(base, files, {"a.py": (1, 1, 0), "new.py": (2, 0, 0)}) == []  # split
    assert _rises(base, files, {"renamed.py": (3, 1, 0)}) == []
    assert len(_rises(base, files, {"a.py": (3, 1, 0), "new.py": (1, 0, 0)})) == 1
    assert len(_rises(base, files, {"a.py": (1, 1, 0), "new.py": (2, 0, 1)})) == 1
