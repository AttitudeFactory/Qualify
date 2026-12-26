"""Offline guard: every text field is at least 16px on phones and touch screens.

iOS Safari enlarges the page when a field with smaller text takes focus and leaves it
enlarged. One shared rule in `assets/qualify.css` covers every Radix text field; these
checks keep it there, keep stylesheets from undoing it, and keep raw `<input>` /
`<textarea>` elements (which the rule does not reach) out of the screens. No server.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parent
_ASSETS = _APP_ROOT.parent / "assets"

_TOUCH_QUERY = "(max-width: 767px), (pointer: coarse)"
_FIELD_RULE = ".radix-themes :is(.rt-TextFieldInput, .rt-TextAreaInput)"

#: A selector's subject that is a text field.
_FIELD_SUBJECT = re.compile(r"\.rt-Text(?:Field(?:Input|Root)|Area(?:Input|Root))\b")
_FIELD_ELEMENT = re.compile(r"(?<![\w.#-])(?:input|textarea)(?![\w-])")
#: 16px or more: the Radix steps from 3 up, or a literal in px or rem.
_ALLOWED_SIZE = re.compile(
    r"(?:var\(--font-size-[3-9]\)|(?:1[6-9]|[2-9]\d|\d{3,})(?:\.\d+)?px|[1-9]\d*(?:\.\d+)?rem)"
    r"(?:\s*!important)?"
)
_PLACEHOLDER = re.compile(r"::(?:-\w+-)?(?:input-)?placeholder")
_FINE_POINTER = re.compile(r"\(\s*pointer\s*:\s*fine\s*\)")
#: Input types that take no typed text, so focusing them never enlarges the page.
_NON_TEXT_TYPES = {"hidden", "range", "checkbox", "radio", "file"}


def _rules(css: str) -> Iterator[tuple[tuple[str, ...], str, str]]:
    """`(enclosing at-rules, selector list, declarations)` of every style rule."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    stack: list[list[str]] = []  # [selector or at-rule, its declarations so far]
    buffer = ""
    for token in re.split(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{};])""", css):
        if token == "{":
            stack.append([" ".join(buffer.split()), ""])
            buffer = ""
        elif token == "}":
            if stack:
                selector, body = stack.pop()
                if not selector.startswith("@"):
                    at_rules = tuple(s for s, _ in stack if s.startswith("@"))
                    yield at_rules, selector, body + buffer
            buffer = ""
        elif token == ";":
            # kept with its rule, so that a nested block does not take it for its selector
            if stack and not stack[-1][0].startswith("@"):
                stack[-1][1] += buffer + ";"
            buffer = ""
        else:
            buffer += token


def _split_top(selector: str, separators: str) -> list[str]:
    """Split on any of `separators` outside parentheses and brackets."""
    parts, depth, current = [], 0, ""
    for char in selector:
        depth += char in "(["
        depth -= char in ")]"
        if depth == 0 and char in separators:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [part.strip() for part in parts if part.strip()]


def _targets_text_field(selector: str) -> bool:
    """Whether the element the selector styles (its last compound) is a text field."""
    for single in _split_top(selector, ","):
        compounds = _split_top(single, " >+~\n\t")
        if not compounds:
            continue
        if _PLACEHOLDER.search(compounds[-1]):
            continue  # the hint text, not what is typed
        # what an element contains or is not says nothing about what it is
        subject = re.sub(r":(?:has|not)\((?:[^()]|\([^()]*\))*\)", "", compounds[-1])
        subject = re.sub(r"\[[^\]]*\]", "", subject)
        if _FIELD_SUBJECT.search(subject) or _FIELD_ELEMENT.search(subject):
            return True
    return False


def _needs_a_mouse(at_rule: str) -> bool:
    """Whether an at-rule applies only with `pointer: fine`, in every branch of its query."""
    return at_rule.startswith("@media") and all(
        _FINE_POINTER.search(branch) and not re.search(r"\b(?:not|or)\b", branch)
        for branch in _split_top(at_rule.removeprefix("@media"), ",")
    )


def _small_field_fonts(css: str) -> list[str]:
    found = []
    for at_rules, selector, body in _rules(css):
        if any(map(_needs_a_mouse, at_rules)) or not _targets_text_field(selector):
            continue
        for declaration in body.split(";"):
            name, _, value = declaration.partition(":")
            if name.strip() in ("font-size", "font") and not _ALLOWED_SIZE.fullmatch(value.strip()):
                found.append(f"{selector} {{ {declaration.strip()} }}")
    return found


def _redefines_body_size(css: str) -> bool:
    """Whether the stylesheet changes the variable the shared rule reads."""
    return any(
        declaration.partition(":")[0].strip() == "--font-size-3"
        for _, _, body in _rules(css)
        for declaration in body.split(";")
    )


def test_shared_rule_gives_touch_fields_16px() -> None:
    css = (_ASSETS / "qualify.css").read_text(encoding="utf-8")
    sizes = [
        declaration.partition(":")[2].strip()
        for at_rules, selector, body in _rules(css)
        if at_rules == (f"@media {_TOUCH_QUERY}",) and selector == _FIELD_RULE
        for declaration in body.split(";")
        if declaration.partition(":")[0].strip() == "font-size"
    ]
    assert sizes == ["var(--font-size-3)"], f"missing `{_FIELD_RULE}` in @media {_TOUCH_QUERY}"


def test_no_stylesheet_shrinks_a_text_field() -> None:
    found = [
        f"{sheet.name}: {rule}"
        for sheet in sorted(_ASSETS.glob("*.css"))
        for rule in _small_field_fonts(sheet.read_text(encoding="utf-8"))
    ]
    assert not found, "a text field under 16px makes iOS enlarge the page:\n" + "\n".join(found)


def test_no_stylesheet_redefines_the_16px_variable() -> None:
    found = [
        sheet.name
        for sheet in sorted(_ASSETS.glob("*.css"))
        if _redefines_body_size(sheet.read_text(encoding="utf-8"))
    ]
    assert not found, f"`--font-size-3` must stay Radix's 16px: {found}"
    assert _redefines_body_size(".radix-themes { color: red; --font-size-3: 14px }")
    assert not _redefines_body_size(".q-a { font-size: var(--font-size-3); }")


def test_the_stylesheet_check_catches_a_small_field() -> None:
    bad = """
    /* .rt-TextFieldInput { font-size: 1px } */
    @media (max-width: 767px) {
      @supports (field-sizing: content) {
        .q-a, .q-b :is(input, textarea):focus { color: red; font-size: 14px; }
      }
      .q-c .rt-TextAreaInput { font-size: var(--font-size-2) }
    }
    .q-d input[type="text"] { font: inherit; }
    .q-e:has(input:focus) .q-note { font-size: 12px; }
    .rt-TextFieldRoot { font-size: var(--font-size-4); }
    .q-f textarea { font-size: 15.5px; }
    .q-g input { font-size: 0.875rem; }
    .q-h input { font-size: 12px; & + span { color: red; } }
    @media (max-width: 767px), (pointer: fine) { .q-i input { font-size: 13px; } }
    """
    assert len(_small_field_fonts(bad)) == 7


def test_the_stylesheet_check_accepts_what_cannot_enlarge_the_page() -> None:
    good = """
    .q-a input { font-size: 16px; }
    .q-b textarea { font-size: 18.5px !important; }
    .q-c input { font-size: 1rem; }
    .q-d input { font-size: 1.25rem; }
    .q-e input::placeholder { font-size: 12px; }
    .q-f .rt-TextFieldInput::-webkit-input-placeholder { font-size: 12px; }
    @media (pointer: fine) { .q-g input { font-size: 13px; } }
    @media (min-width: 768px) and (pointer: fine) { .q-h textarea { font-size: 14px; } }
    """
    assert _small_field_fonts(good) == []


def _is_allowed_raw_field(path: Path, call: ast.Call) -> bool:
    values = {
        kw.arg: kw.value.value
        for kw in call.keywords
        if kw.arg and isinstance(kw.value, ast.Constant)
    }
    if values.get("hidden") is True or values.get("type") in _NON_TEXT_TYPES:
        return True
    # the bot trap of the landing form: off screen and out of the tab order
    return path.name == "auth_pages.py" and values.get("id") == "interest-website"


def test_screens_use_no_raw_text_field() -> None:
    found = []
    for path in sorted(_APP_ROOT.rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and ast.unparse(node.func) in ("rx.el.input", "rx.el.textarea")
                and not _is_allowed_raw_field(path, node)
            ):
                found.append(f"{path.relative_to(_APP_ROOT.parent)}:{node.lineno}")
    assert not found, (
        "raw text fields escape the shared 16px rule; use rx.input / rx.text_area or give "
        "them 16px on touch: " + ", ".join(found)
    )
