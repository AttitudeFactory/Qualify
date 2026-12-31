"""Static guard: a repeated UI piece exists once, in `Qualify/ui` (m-25455919).

Sibling of `test_design_debt_guard.py` (same page modules, pure AST, no Reflex import), whose
name resolver it reuses: a label held in a constant, an icon chosen by `rx.cond` or a string a
page's helper receives as an argument are read where the button is built. One rule per row of
`_RULES`; a page that draws one of these by hand fails.

A hand-made piece that is right where it is goes in `_ALLOWED`, by file and function, with its
rules and its reason. An entry that no longer matches fails. A button built by a page's helper
is reported at the helper: search its callers for the word or the icon.

Not detected: a button built by another call (`rx.box(on_click=...)`, a helper of `Qualify/ui`),
icons or words that arrive through state, lambdas, loops or methods, a back or retry worded
another way («Regresar», «Probar otra vez»), a way back that reads «Volver a» + a word
ending like an infinitive, a one-item accordion spread from a name or a
comprehension, a confirmation made with
`rx.dialog`, a failed read whose button is not beside the error (or whose error is not a
`callout(..., "error")`), a row of chips or a select that filters without «filter» in its value
or handler, a fold made with `rx.cond`, an empty state or a foot with its own classes.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping
from functools import cache

import pytest

from .test_design_debt_guard import _dotted, _is_button, _Pages, _Scope
from .test_design_system_guard import _page_modules

Offence = tuple[str, str, str, int]  # rule, file, function, line

_RULES: dict[str, str] = {
    "dialog": "a hand-made rx.alert_dialog -> ui.confirm_dialog, or ui.unsaved_dialog",
    "back-arrow": "a button or link with a left arrow -> ui.back_link (to a place) or "
    "ui.step_foot / ui.step_back_button (one step back)",
    "back-word": "a button that says «Atrás» or «Volver» -> ui.back_link (to a place) or "
    "ui.step_foot / ui.step_back_button (one step back)",
    "retry": "an error callout with its own «Reintentar» -> ui.retry_callout",
    "tabs": "rx.segmented_control -> ui.tab_strip (sister lists) or ui.filter_row with "
    "ui.choice_chip (a filter)",
    "filter": "a select that filters -> ui.filter_select",
    "fold": "a hand-made fold -> ui.fold",
    "piece-class": "the classes or padding of a shared piece -> ui.empty_state, ui.fold, "
    "ui.step_foot, ui.tab_strip",
}

_ARROWS = {"arrow-left", "chevron-left"}
# «Volver a + infinitive» is «do it again» («Volver a conectar»), not a way back.
_BACK_START = re.compile(r"Atrás|‹|Volver a (?!\w+(?:ar|er|ir)(?:l[aeo]s?|se|me|te|nos)?\b)")
_CLASSES = re.compile(r"(?<![\w-])q-(?:empty|fold|step-foot|list-tabs)(?![\w-])")
_RETRY_NAME = re.compile(r"RETRY|^_?TRY_AGAIN")
_RETRY_WORDS = ("Reintentar", "Intentar de nuevo", "Volver a intentar")
_BOXES = ("rx.box", "rx.flex", "rx.hstack", "rx.vstack", "rx.center", "rx.fragment")

# Exceptions of docs/design-system.md §12.
_RESTORES = "brings an earlier value back, not a way back"
_WAY_OUT = "the screen's way out, a full button in its content rather than the head's back link"

_LOCKED_FOOT = "the locked step's foot, only a way out"

_ALLOWED: dict[tuple[str, str], tuple[tuple[str, ...], str]] = {
    ("ad_month_plan_ui.py", "_plan"): (("tabs",), "sets which month the card shows"),
    ("brand_style_choice_page.py", "step"): (
        ("back-arrow",),
        "pager between the options, not a way back",
    ),
    ("catalog_cut_page.py", "_timeline"): (
        ("back-arrow", "back-word"),
        "«Atrás» moves the video one frame back",
    ),
    ("catalog_cutout_page.py", "_close_view"): (
        ("tabs",),
        "view mode: the original or the cut-out picture",
    ),
    ("clip_editor_view.py", "_flow_tab_bar"): (("tabs",), "view mode of the editor's step"),
    ("clip_editor_view.py", "_ref_seg"): (("tabs",), "sets a value of a reference"),
    ("clip_editor_view.py", "_speed"): (("tabs",), "sets the speed of a block"),
    ("components.py", "_arrow"): (("back-arrow",), "pager arrow, not a way back"),
    ("content_generator.py", "_avatar_section"): (("tabs",), "sets who speaks"),
    ("content_generator.py", "_duration_select"): (("tabs",), "sets the length"),
    ("content_generator.py", "_section_channel"): (("tabs",), "sets the length"),
    ("content_generator.py", "_slide_generated_fields"): (("tabs",), "sets the seconds of a slide"),
    ("content_generator.py", "_slide_icon_button"): (
        ("back-arrow",),
        "moves a slide, not a way back",
    ),
    ("content_generator.py", "_slide_stock_fields"): (
        ("tabs",),
        "sets the text printed on a slide",
    ),
    ("content_generator.py", "_source_tabs"): (
        ("tabs",),
        "view mode: where the picture comes from",
    ),
    ("content_generator.py", "_variant_switch"): (("tabs",), "view mode: which variant is shown"),
    ("content_generator.py", "_voice_select"): (("tabs",), "sets the voice's gender"),
    ("creative_wizard_pages.py", "_board_tabs"): (
        ("tabs",),
        "the board's lists, hooked by `data-sort-tab`",
    ),
    ("creative_wizard_pages.py", "_stage_nav_button"): (
        ("back-arrow",),
        "pager between categories, not a way back",
    ),
    ("creators_compare_page.py", "_mobile"): (("back-arrow",), "pager arrow, not a way back"),
    ("creators_page.py", "_problem_card"): (
        ("retry",),
        "reads a creator again: an action that may be charged",
    ),
    ("discover_reels.py", "_preparing"): (
        ("piece-class",),
        "a wait centred like `empty_state`, not an empty state",
    ),
    ("media_carousel.py", "_arrow"): (("back-arrow",), "slide arrow, not a way back"),
    ("planner_drawer.py", "_more_options"): (("tabs",), "sets the post's format"),
    ("planner_page.py", "_view_toggle"): (("tabs",), "view mode: list or calendar"),
    ("planner_page.py", "_week_arrow"): (("back-arrow",), "week arrow, not a way back"),
    ("variations_view.py", "_angles_review"): (
        ("retry",),
        "generates again: an action that may be charged",
    ),
    ("whatsapp_menu_map_ui.py", "_segments"): (("tabs",), "view mode and values of the menu map"),
    ("ad_forms_page.py", "_editor"): (("back-word",), _LOCKED_FOOT),
    ("ad_results_page.py", "_edit_confirmation"): (
        ("back-word",),
        "the confirmation's safe answer",
    ),
    ("brand_style_ui.py", "_previous_row"): (("back-word",), _RESTORES),
    ("business_info_page.py", "_payments"): (("back-word",), _WAY_OUT),
    ("catalog_page.py", "_new_product_footer"): (("back-word",), _WAY_OUT),
    ("catalog_page.py", "_create_with_product_button"): (("back-word",), _WAY_OUT),
    ("clip_made_editor_view.py", "_closed"): (("back-word",), _WAY_OUT),
    ("clip_text_ai_view.py", "_quiet_button"): (("back-word",), _RESTORES),
    ("content_generator.py", "_context_ai_tools"): (("back-word",), _RESTORES),
    ("content_generator.py", "_parts_way_out"): (("back-word",), _WAY_OUT),
    ("followups_page.py", "_to_comments"): (("back-word",), _WAY_OUT),
    ("followups_page.py", "_back_while_sending"): (("back-word",), _WAY_OUT),
    ("followups_page.py", "_done_actions"): (("back-word",), _WAY_OUT),
    ("ice_breakers_panel.py", "_questions"): (("back-word",), _RESTORES),
    ("promotion_page.py", "_blocked_preparation"): (("back-word",), _WAY_OUT),
    ("promotion_page.py", "_wizard"): (("back-word",), _LOCKED_FOOT),
    ("promotion_story_ui.py", "story_empty"): (("back-word",), _WAY_OUT),
    ("whatsapp_menu_upgrade_ui.py", "_button"): (
        ("back-word",),
        "closes the menu proposal («Volver a tus respuestas»)",
    ),
    ("whatsapp_tab_menu.py", "_import_choose"): (("back-word",), _WAY_OUT),
    ("whatsapp_tab_menu.py", "_import_review"): (("back-word",), _WAY_OUT),
}


def _is_call(node: ast.AST, *names: str) -> bool:
    return isinstance(node, ast.Call) and _dotted(node.func) in names


def _deep(pages: _Pages, node: ast.AST, seen: set[int]) -> Iterator[ast.AST]:
    """`node`, all it holds and all its names and helpers may stand for. Event handlers are
    left out: what a click does draws nothing."""
    if id(node) in seen:
        return
    seen.add(id(node))
    yield node
    if isinstance(node, ast.Name | ast.Attribute | ast.Subscript | ast.Call):
        # What a name was given comes as written: the resolver alone drops `S.some_var`.
        given = pages._held(node) if isinstance(node, ast.Name) else []
        for held in [*given, *(held for held, _ in pages._expand(node))]:
            if isinstance(held, ast.expr):
                yield from _deep(pages, held, seen)
    for child in ast.iter_child_nodes(node):
        if not (isinstance(child, ast.keyword) and (child.arg or "").startswith("on_")):
            yield from _deep(pages, child, seen)


def _strings(pages: _Pages, node: ast.AST) -> Iterator[str]:
    for found in _deep(pages, node, set()):
        if isinstance(found, ast.Constant) and isinstance(found.value, str):
            yield found.value


def _names(nodes: list[ast.AST]) -> Iterator[str]:
    for node in nodes:
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr


def _drawn(pages: _Pages, button: ast.Call) -> list[ast.AST]:
    """All a button shows: its children and props, handlers aside."""
    seen: set[int] = set()
    parts = [*button.args, *(k for k in button.keywords if not (k.arg or "").startswith("on_"))]
    return [found for part in parts for found in _deep(pages, part, seen)]


def _has_icon(pages: _Pages, button: ast.Call, drawn: list[ast.AST], icons: set[str]) -> bool:
    named = [k.value for k in button.keywords if k.arg == "icon"]
    if _dotted(button.func) == "rx.icon_button":
        named += button.args[:1]
    for node in drawn:
        if isinstance(node, ast.Call) and _dotted(node.func) == "rx.icon":
            named += [*node.args[:1], *(k.value for k in node.keywords if k.arg == "tag")]
    return any(icons.intersection(_strings(pages, value)) for value in named)


def _says_back(pages: _Pages, button: ast.Call) -> bool:
    seen: set[int] = set()
    children = [found for arg in button.args for found in _deep(pages, arg, seen)]
    words = {
        node.value.strip()
        for node in children
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    # `BACK_LABEL` imported from `Qualify/ui` is not followed: with no words, its name says it.
    back = any(word == "Volver" or _BACK_START.match(word) for word in words)
    return back or (not words and "BACK_LABEL" in _names(children))


def _values(pages: _Pages, node: ast.expr, seen: set[int] | None = None) -> Iterator[ast.expr]:
    """The components `node` may put in its place: conditionals, names and helpers."""
    seen = set() if seen is None else seen
    for held, _ in pages._expand(node):
        if not isinstance(held, ast.expr) or id(held) in seen:
            continue
        seen.add(id(held))  # a helper may draw itself
        if _is_call(held, "rx.cond", "rx.match"):
            for branch in held.args[1:]:
                last = branch.elts[-1] if isinstance(branch, ast.Tuple) else branch
                yield from _values(pages, last, seen)
        else:
            yield held


def _is_error_callout(node: ast.expr) -> bool:
    if not _is_call(node, "callout", "ui.callout"):
        return False
    tone = [*node.args[1:2], *(k.value for k in node.keywords if k.arg == "tone")]
    return any(isinstance(value, ast.Constant) and value.value == "error" for value in tone)


def _is_retry(pages: _Pages, node: ast.expr) -> bool:
    """Whether `node` is a «Reintentar» button, alone or in a box of its own. A button deeper
    in a sibling section retries that section's own thing, not the error beside it. A page's
    `*button` helper is judged by what it is given."""
    for value in _values(pages, node):
        inner = [value]
        if _is_call(value, *_BOXES) and len(value.args) == 1:  # a box of the button's own
            inner = list(_values(pages, value.args[0]))
        for button in inner:
            if not (isinstance(button, ast.Call) and _dotted(button.func).endswith("button")):
                continue
            drawn = _drawn(pages, button)
            given = button.args if _is_button(button) else [*button.args, *button.keywords]
            if (
                _has_icon(pages, button, drawn, {"refresh-cw"})
                or any(
                    word in text
                    for arg in given
                    for text in _strings(pages, arg)
                    for word in _RETRY_WORDS
                )
                or any(_RETRY_NAME.search(name) for name in _names(drawn))
            ):
                return True
    return False


def _has_retry_sibling(pages: _Pages, call: ast.Call) -> bool:
    if _dotted(call.func) in {"rx.cond", "rx.match"}:
        return False  # its arguments are alternatives, not siblings
    errors = [
        index
        for index, arg in enumerate(call.args)
        if any(map(_is_error_callout, _values(pages, arg)))
    ]
    return bool(errors) and any(
        _is_retry(pages, arg)
        for index, arg in enumerate(call.args)
        if any(error != index for error in errors)
    )


def _broken_rules(pages: _Pages, plain: _Pages, node: ast.AST) -> Iterator[str]:
    """The rules this one node breaks. In `plain` a helper's parameters hold nothing: one
    caller's «Reintentar» must not turn every button of a shared helper into a retry."""
    if isinstance(node, ast.Attribute):
        if node.attr == "alert_dialog":
            yield "dialog"
        elif _dotted(node).endswith("segmented_control.root"):
            yield "tabs"
        elif node.attr == "PAD_EMPTY":
            yield "piece-class"
    # `seg = rx.segmented_control` hides the `.root` that follows.
    if isinstance(node, ast.Assign) and _dotted(node.value).endswith("segmented_control"):
        yield "tabs"
    if isinstance(node, ast.ImportFrom):
        imported = {alias.name for alias in node.names}
        if "alert_dialog" in imported:
            yield "dialog"
        if "segmented_control" in imported:
            yield "tabs"
        if node.module == "reflex" and "accordion" in imported:
            yield "fold"
    if not isinstance(node, ast.Call):
        return
    name = _dotted(node.func)
    if _is_button(node) or name in {"rx.link", "rx.el.a"}:
        if _has_icon(pages, node, _drawn(pages, node), _ARROWS):
            yield "back-arrow"
        if _says_back(pages, node):
            yield "back-word"
    if _has_retry_sibling(plain, node):
        yield "retry"
    if name == "rx.select.root":
        for keyword in node.keywords:
            if keyword.arg in {"value", "default_value", "on_change"}:
                found = _deep(pages, keyword.value, set())
                if any("filter" in word.lower() for word in _names(list(found))):
                    yield "filter"
    if name in {"rx.el.details", "rx.el.summary"}:
        yield "fold"
    if name == "rx.accordion.root" and len(node.args) == 1:
        only = node.args[0]
        if isinstance(only, ast.Starred) and isinstance(only.value, ast.List | ast.Tuple):
            only = only.value.elts[0] if len(only.value.elts) == 1 else only
        if any(_is_call(value, "rx.accordion.item") for value in _values(pages, only)):
            yield "fold"
    for keyword in node.keywords:
        if keyword.arg == "class_name":
            if any(map(_CLASSES.search, _strings(pages, keyword.value))):
                yield "piece-class"


def _functions(node: ast.AST, inside: str = "<module>") -> Iterator[tuple[ast.AST, str]]:
    """Every node with the innermost `def` that holds it."""
    for child in ast.iter_child_nodes(node):
        name = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else inside
        yield child, name
        yield from _functions(child, name)


def _offences(sources: Mapping[str, str]) -> list[Offence]:
    pages, plain = _Pages(sources), _Pages(sources)
    trees = {name: pages.module(name)[0] for name in sorted(sources)}
    for name, tree in trees.items():
        pages._bind_arguments(tree)  # a helper's parameters hold what its callers give
        # The same tree, so a node is found in both.
        plain.modules[name] = tree, plain.scopes.setdefault(id(tree), _Scope(f"{name}.py", None))
        plain._index(tree, plain.modules[name][1])
    return sorted(
        {
            (rule, f"{name}.py", function, node.lineno)
            for name, tree in trees.items()
            for node, function in _functions(tree)
            for rule in _broken_rules(pages, plain, node)
        },
        key=lambda offence: (offence[1], offence[3], offence[0]),
    )


@cache
def _app_offences() -> list[Offence]:
    return _offences({p.stem: p.read_text(encoding="utf-8") for p in _page_modules()})


def test_no_page_copies_a_shared_piece() -> None:
    found = [
        f"Qualify/{file}:{line} ({function}) {_RULES[rule]}"
        for rule, file, function, line in _app_offences()
        if rule not in _ALLOWED.get((file, function), ((),))[0]
    ]
    assert not found, "Copies of a shared piece:\n" + "\n".join(found)


def test_allowlist_is_honest() -> None:
    present = {(file, function, rule) for rule, file, function, _ in _app_offences()}
    stale = [(*key, rule) for key, (rules, _) in _ALLOWED.items() for rule in rules]
    stale = [entry for entry in stale if entry not in present]
    assert not stale, f"No longer matches, remove from _ALLOWED: {stale}"
    assert all(set(rules) <= set(_RULES) and reason for rules, reason in _ALLOWED.values())


def _probe(source: str) -> set[str]:
    return {rule for rule, *_ in _offences({"page": source})}


@pytest.mark.parametrize(
    ("rule", "source"),
    [
        ("dialog", "rx.alert_dialog.root(rx.alert_dialog.content())"),
        ("dialog", "ask = rx.alert_dialog\nask.root()"),
        ("dialog", "from reflex import alert_dialog\nalert_dialog.root()"),
        ("back-arrow", 'rx.button(rx.icon("arrow-left"), "Galería")'),
        ("back-arrow", 'rx.button(rx.icon(rx.cond(x, "chevron-left", "arrow-left")), "Chat")'),
        ("back-arrow", 'rx.button(rx.cond(x, rx.icon("arrow-left"), rx.icon("plus")), "a")'),
        ("back-arrow", 'rx.link(rx.icon("chevron-left"), "Tu marca", href="/brand")'),
        ("back-arrow", 'button_link("a", rx.icon(tag="arrow-left"), href="/")'),
        ("back-arrow", 'rx.icon_button("chevron-left")'),
        ("back-arrow", '_I = "arrow-left"\nrx.el.button(rx.icon(_I))'),
        ("back-arrow", 'mark = rx.icon("arrow-left")\nrx.button(mark, "a")'),
        (
            "back-arrow",
            "def _b(label, icon):\n    return rx.button(rx.icon(icon), label)\n"
            '_b("a", "arrow-left")',
        ),
        ("back-word", 'rx.button("Volver", on_click=S.back)'),
        ("back-word", '_B = "Atrás"\nrx.button(rx.text(_B))'),
        ("back-word", "from .ui.steps import BACK_LABEL\nrx.button(BACK_LABEL)"),
        ("back-word", 'rx.button(rx.cond(x, "Volver", "Salir"))'),
        ("back-word", 'def _b(label):\n    return rx.button(label)\n_b("Atrás")'),
        ("back-word", 'rx.button("‹ Galería", on_click=S.back)'),
        ("back-word", 'rx.button("Volver a la galería", on_click=S.back)'),
        ("back-word", 'rx.button("Atrás un paso", on_click=S.back)'),
        ("back-word", 'rx.button("Volver a Tu marca", on_click=S.back)'),
        ("retry", 'rx.vstack(callout(e, "error"), rx.button("Reintentar", on_click=S.load))'),
        ("retry", 'rx.box(callout(e, "error"), rx.button("Intentar de nuevo", on_click=S.load))'),
        ("retry", 'rx.box(callout(e, "error"), rx.button("Volver a intentar", on_click=S.load))'),
        (
            "retry",
            'rx.box(rx.cond(x, callout(e, tone="error")), '
            'rx.flex(rx.button(rx.icon("refresh-cw"))))',
        ),
        ("retry", 'rx.box(callout(e, "error"), rx.button(RETRY_LABEL, on_click=S.load))'),
        (
            "retry",
            "def _button(label):\n    return rx.button(label)\n"
            'rx.box(callout(e, "error"), _button("Reintentar"))',
        ),
        ("retry", 'rx.box(callout(e, "error"), rx.cond(x, rx.button(C.TRY_AGAIN), rx.box()))'),
        ("tabs", 'rx.segmented_control.root(rx.segmented_control.item("a", value="a"))'),
        ("tabs", "seg = rx.segmented_control\nseg.root()"),
        ("filter", "rx.select.root(value=S.status_filter, on_change=S.pick)"),
        ("filter", "rx.select.root(value=S.status, on_change=S.set_filter)"),
        (
            "filter",
            "def _s(value):\n    return rx.select.root(value=value)\n_s(S.filter_account)",
        ),
        ("fold", 'rx.el.details(rx.el.summary("a"))'),
        ("fold", 'rx.accordion.root(rx.accordion.item(header="a"), type="single")'),
        ("fold", 'one = rx.accordion.item(header="a")\nrx.accordion.root(one)'),
        ("fold", "from reflex import accordion\naccordion.root()"),
        ("fold", 'rx.accordion.root(*[rx.accordion.item(header="a")])'),
        ("piece-class", 'rx.box(class_name="q-empty")'),
        ("piece-class", 'rx.box(class_name="q-step-foot q-step-foot--drawer")'),
        ("piece-class", '_C = "q-fold"\nrx.box(class_name=rx.cond(x, _C, ""))'),
        ("piece-class", 'rx.box(class_name=f"q-list-tabs {extra}")'),
        ("piece-class", "rx.box(padding=T.PAD_EMPTY)"),
    ],
)
def test_rule_catches_a_copy(rule: str, source: str) -> None:
    assert rule in _probe(source)


@pytest.mark.parametrize(
    "source",
    [
        'confirm_dialog("a", confirm="Borrar", on_confirm=S.go, open=S.asking)',
        "rx.dialog.root(rx.dialog.content(form))",
        'back_link("Galería", href="/catalog")',
        'rx.button(rx.icon("arrow-right"), "Siguiente", on_click=S.go_back)',
        'rx.button("Volver a intentar", aria_label="Volver")',
        'rx.button("Volver a conectar", on_click=S.connect)',
        'rx.button("Volver a ofrecerlo", on_click=S.offer)',
        'step_foot("Siguiente", step=2, on_primary=S.go, on_back=S.back, back_label="Atrás")',
        'rx.callout(rx.icon("arrow-left"))\ncallout("Toca Volver", "info", icon="arrow-left")',
        'retry_callout(S.error, S.load)\nrx.button("Reintentar", on_click=S.publish)',
        'rx.box(callout(e, "warn"), rx.button("Reintentar"))',
        'rx.box(callout(e, "error"), rx.button("Publicar", on_click=S.retry))',
        'rx.cond(x, callout(e, "error"), rx.button("Reintentar"))',
        'rx.box(rx.hstack(rx.text("a"), rx.button(rx.icon("refresh-cw"))), callout(e, "error"))',
        (
            "def _button(label):\n    return rx.button(label)\n"
            '_button("Reintentar")\nrx.box(callout(e, "error"), _button("Abrir"))'
        ),
        '_B = "Vuelve luego"\nrx.button(vm_BACK_LABEL, _B)',
        'rx.accordion.root(*[rx.accordion.item(header="a"), rx.accordion.item(header="b")])',
        'rx.box(callout(e, "error"), rx.box(rx.box(rx.button("Reintentar"))))',
        'def _f(x):\n    return rx.cond(x, _f(x), "a")\nrx.box(callout(e, "error"), _f(y))',
        'tab_strip(TABS, value=S.tab, on_change=S.pick, label="a", select_id="b")',
        "rx.select.root(value=S.currency, on_change=S.set_currency)",
        'fold("a", content)',
        'rx.accordion.root(rx.accordion.item(header="a"), rx.accordion.item(header="b"))',
        "rx.accordion.root(rx.foreach(S.rows, _row))",
        'step_foot("a", step=1, on_primary=S.go, class_name="q-plan-more")',
        'rx.box(class_name="q-fold-chevron q-empty-note")',
    ],
)
def test_rules_let_a_legitimate_use_through(source: str) -> None:
    assert _probe(source) == set()


def test_an_offence_is_named_by_its_function() -> None:
    source = 'def _bar():\n    def _one():\n        return rx.button("Volver")\n'
    assert _offences({"page": source}) == [("back-word", "page.py", "_one", 3)]
