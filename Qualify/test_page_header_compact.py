"""m-25142793: on a phone the page header collapses to one pinned line.

Offline: `page_header` renders one DOM in reading order (top → bar → subtitle) with the
title, the actions and the toggle in the bar; the stylesheet pins only the bar at
≤ 640 px (the sheet gives up its box), keeps one blurred surface, clears the notch and
keeps the toggle a 44 px target; `glass-nav.js` measures the bar when the sheet has no
box; the JS that aligns content under the header reads the same pinned element.
"""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path
from typing import Any

import reflex as rx

from Qualify import home_page
from Qualify.test_route_history import _node
from Qualify.test_sticky_header_offsets import _HARNESS, _SCRIPT
from Qualify.ui import tokens as T
from Qualify.ui.layout import SUBTITLE_ID, page_header

_ASSETS = Path(__file__).parent.parent / "assets"
_CSS = (_ASSETS / "qualify.css").read_text(encoding="utf-8")


def _classes(node: dict[str, Any]) -> str:
    for prop in node.get("props", []):
        match = re.match(r'className:"([^"]*)"', prop)
        if match:
            return match.group(1)
    return ""


def _find(node: dict[str, Any], cls: str) -> dict[str, Any] | None:
    if cls in _classes(node).split():
        return node
    for child in node.get("children", []):
        found = _find(child, cls)
        if found is not None:
            return found
    return None


def _phone_block() -> str:
    out = []
    for match in re.finditer(r"@media \(max-width: 640px\)\s*\{", _CSS):
        depth, i = 1, match.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(_CSS[i], 0)
            i += 1
        out.append(_CSS[match.end() : i])
    return "\n".join(out)


def _rule(css: str, selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match is not None, selector
    return match.group(1)


def _header(**kwargs: Any) -> dict[str, Any]:
    return page_header(
        "Tu semana",
        "Tus publicaciones de la semana.",
        rx.button("Programar publicación"),
        **kwargs,
    ).render()


def test_the_bar_is_the_old_row_and_the_phone_copies_sit_outside_it() -> None:
    head = _header(badge=rx.badge("3"), kicker=rx.text("Paso 1"))
    assert _classes(head).split() == ["q-page-header", "q-page-head"]
    order = [_classes(child).split()[0] for child in head["children"]]
    assert order == ["q-page-head-top", "q-page-head-bar", "q-page-head-sub"]
    bar = _find(head, "q-page-head-bar")
    assert bar is not None
    # item for item: title column, actions, toggle
    items = [_classes(child).split()[0] for child in bar["children"]]
    assert items == [
        "q-page-head-main",
        "q-page-head-actions",
        "q-page-head-toggle",
    ]
    main = _find(bar, "q-page-head-main")
    assert main is not None
    column = [_classes(child).split() for child in main["children"]]
    assert column[0] == ["q-page-head-kicker", "q-page-head-wide"]
    assert "q-page-head-title" in column[1]
    assert column[2] == ["q-page-head-desc", "q-page-head-wide"]
    # the chip and the kicker's phone copy live outside the bar (they scroll away)
    top = str(_find(head, "q-page-head-top"))
    assert "q-business-chip" in top and "q-page-head-kicker" in top
    assert "q-business-chip" not in str(bar)
    # still exactly one h1, described by the subtitle
    rendered = str(head)
    assert rendered.count('"h1"') == 1
    assert "aria-describedby" in str(_find(head, "q-page-head-title"))
    assert SUBTITLE_ID in str(_find(head, "q-page-head-title"))
    assert SUBTITLE_ID in str(_find(head, "q-page-head-desc"))
    # the phone's subtitle copy is read as content (the wide copy is hidden there)
    assert "aria-hidden" not in str(_find(head, "q-page-head-sub"))
    assert SUBTITLE_ID not in str(_find(head, "q-page-head-sub"))
    # m-25465482: readable over the canvas, not the muted grey
    assert "var(--gray-12)" in str(_find(head, "q-page-head-sub"))


def test_no_actions_box_no_subtitle_and_no_description_when_none_are_given() -> None:
    head = page_header("Por responder").render()
    assert _find(head, "q-page-head-actions") is None
    assert _find(head, "q-page-head-sub") is None
    assert _find(head, "q-page-head-desc") is None
    assert "aria-describedby" not in str(head)
    assert _find(head, "q-theme-toggle") is not None


def test_a_var_subtitle_still_describes_the_title() -> None:
    head = page_header("Tus redes", rx.Var.create("Conecta tus cuentas")).render()
    rendered = str(head)
    assert "aria-describedby" in rendered and SUBTITLE_ID in rendered


def test_phone_pins_only_the_bar_as_the_one_glass_surface() -> None:
    phone = _phone_block()
    # the bar's copy of the kicker and the subtitle belongs to the wide layout only
    assert "display: none" in _rule(phone, ".q-page-head-wide")
    sheet = _rule(phone, ".q-page-head")
    assert "display: contents" in sheet and "position: static" in sheet
    bar = _rule(phone, "  .q-page-head-bar")
    assert "position: sticky" in bar and "top: 0" in bar
    assert "backdrop-filter: blur(18px)" in bar
    assert "env(safe-area-inset-top" in bar
    # the pinned line keeps the header's hairline over the content
    assert "box-shadow: inset 0 -1px 0 var(--q-card-edge)" in bar
    # the toggle is out of the flow in the top-right corner, never wrapped
    toggle = _rule(phone, ".q-page-head-toggle")
    assert "position: absolute" in toggle and "right: var(--q-page-x)" in toggle
    target = _rule(phone, ".q-page-head-toggle .rt-IconButton.q-theme-toggle")
    assert "width: 44px" in target and "height: 44px" in target
    # the title wraps, it is never cut
    title = _rule(phone, ".q-page-head-title h1")
    assert "ellipsis" not in title and "nowrap" not in title
    # an actions box that renders nothing takes no row
    assert "display: none" in _rule(phone, ".q-page-head-actions:empty")
    # a selector takes its whole row
    assert "width: 100%" in _rule(phone, ".q-page-head-actions > .rt-SelectTrigger")
    # §12.1: on a phone the actions take a row of their own, edge to edge
    assert "flex: 0 0 calc(100% + 44px + var(--space-2))" in _rule(phone, ".q-page-head-actions")
    # one blurred surface for the header: nothing else in the phone rules blurs
    blurred = [
        sel.strip()
        for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", phone)
        if "q-page-head" in sel and "backdrop-filter" in body
    ]
    assert blurred == [".q-page-head-bar"]


def test_wide_screens_keep_the_wrapping_row() -> None:
    sheet = _rule(_CSS, "\n.q-page-head")
    # the old row's padding (T.PAD_HEADER) is the sheet's padding
    assert "padding: 1.5rem var(--q-page-x) 1rem" in sheet
    assert T.PAD_HEADER == "1.5rem var(--q-page-x) 1rem var(--q-page-x)"
    bar = _rule(_CSS, "\n.q-page-head-bar")
    assert "flex-wrap: wrap" in bar and "gap: var(--space-3)" in bar
    # actions and toggle are no box of their own (actions wrap one by one)
    assert "display: contents" in _rule(_CSS, ".q-page-head-toggle")
    assert "display: none" in _rule(_CSS, ".q-page-head-sub")


def test_the_title_has_one_size_and_no_page_can_change_it() -> None:
    assert "title_size" not in inspect.signature(page_header).parameters
    title = _find(page_header("Tu marca").render(), "q-page-head-title")
    assert title is not None
    heading = title["children"][0]
    assert 'as:"h1"' in heading["props"] and 'size:"6"' in heading["props"]


def test_the_title_is_size_5_on_a_phone() -> None:
    # (0,1,1) beats Radix's `.rt-r-size-6` (0,1,0)
    title = _rule(_phone_block(), ".q-page-head-title h1")
    for prop in ("font-size", "line-height", "letter-spacing"):
        assert f"{prop}: var(--{prop}-5)" in title


def test_the_toggle_keeps_the_corner_on_wide_screens() -> None:
    wide = _CSS.split("/* m-25418612:", 1)[1].split("\n}\n", 1)[0]
    assert "align-items: flex-start" in _rule(wide, "  .q-page-head-bar")
    assert "min-height: 44px" in _rule(wide, "  .q-page-head-title")
    toggle = _rule(wide, "  .q-page-head-toggle")
    assert "position: absolute" in toggle and "top: 0" in toggle and "right: 0" in toggle


def _subtitles() -> list[tuple[str, str]]:
    """Every subtitle literal given to `page_header` (or `_screen`, which passes it on):
    written there, in a branch of `rx.cond`, or in a module constant."""
    app = Path(__file__).parent
    trees = {
        path.stem: ast.parse(path.read_text(encoding="utf-8"))
        for path in app.glob("*.py")
        if not path.name.startswith("test_")
    }
    constants: dict[tuple[str, str], str] = {}
    imported: dict[tuple[str, str], tuple[str, str]] = {}  # (module, name) → its origin
    for stem, tree in trees.items():
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                origin = (node.module or "").split(".")[-1]
                for alias in node.names:
                    imported[stem, alias.asname or alias.name] = (origin, alias.name)
            elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                    constants[stem, target.id] = node.value.value

    def resolve(stem: str, name: str) -> list[str]:
        for _ in range(5):  # a constant may be re-exported
            if (stem, name) in constants:
                return [constants[stem, name]]
            if (stem, name) not in imported:
                return []
            stem, name = imported[stem, name]
        return []

    def texts(stem: str, node: ast.expr) -> list[str]:
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else []
        if isinstance(node, ast.Name):
            return resolve(stem, node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            return resolve(imported.get((stem, node.value.id), ("", ""))[1], node.attr)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "rx.cond":
            return [text for branch in node.args[1:] for text in texts(stem, branch)]
        return []

    found = []
    for name, tree in trees.items():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id not in {"page_header", "_screen", "_panel_page"}:
                continue
            index = 2 if node.func.id == "_panel_page" else 1
            keyword = [k.value for k in node.keywords if k.arg == "subtitle"]
            for value in [*node.args[index : index + 1], *keyword]:
                found += [(name, text) for text in texts(name, value)]
    return found


def test_every_subtitle_ends_like_a_sentence() -> None:
    subtitles = _subtitles()
    assert len(subtitles) > 20  # the walk does find them
    # constants resolve in their own module, not by a name shared with another
    assert ("home_page", home_page.SUBTITLE) in subtitles
    assert [s for s in subtitles if not s[1].endswith((".", "?", "!"))] == []


def test_sticky_height_measures_the_bar_when_the_sheet_has_no_box() -> None:
    result = _node(
        _HARNESS
        + r"""
const bar = header(panel, 60.2);
pageHead.getClientRects = () => [];
pageHead.querySelector = (sel) => sel === '.q-page-head-bar' ? bar : null;
"""
        + _SCRIPT
        + r"""
flush();const phone=panel.values['--q-sticky-header-height'];
bar.height=104;resizeCallback();flush();
console.log(JSON.stringify({phone, wrapped: panel.values['--q-sticky-header-height'],
 watched: watched.has(bar) && watched.has(pageHead)}));
"""
    )
    assert result == {"phone": "61px", "wrapped": "104px", "watched": True}


def test_scripts_align_under_the_pinned_part_of_the_header() -> None:
    script = T.pinned_header_js("panel")
    assert "panel?.querySelector('.q-page-header')" in script
    assert "getClientRects().length" in script and ".q-page-head-bar" in script
    result = _node(
        "const bar={id:'bar'};"
        "const phone={getClientRects:()=>[],querySelector:()=>bar};"
        "const wide={id:'wide',getClientRects:()=>[{}],querySelector:()=>bar};"
        "const pick=(h)=>{const panel={querySelector:()=>h};return " + script + ";};"
        "console.log(JSON.stringify([pick(phone).id, pick(wide).id, pick(null)]));"
    )
    assert result == ["bar", "wide", None]
