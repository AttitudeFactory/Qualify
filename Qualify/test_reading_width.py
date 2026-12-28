"""CONS-12 (m-25418614, docs/design-system.md §12.8): one reading column — 45 rem, on the
left — asked of the shell pieces, never written by a screen."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import reflex as rx

from . import brand_minimal, creative_wizard_pages, promotion_page, publishing_page
from .ui import layout, steps
from .ui import tokens as T
from .ui.primitives import body_class

_APP = Path(__file__).resolve().parent
_CSS = (_APP.parent / "assets" / "qualify.css").read_text()
_NODE = shutil.which("node")
_STATE_REF = re.compile(r"reflex___state____state__\w+?____(\w+?_state)\.(\w+?)_rx_state_")

#: page module -> how many `page_body` / `step_frame` calls ask for the reading column
_SCREENS = {
    "ad_forms_page.py": 1,
    "brand_answers.py": 1,
    "brand_kit_editor.py": 1,
    "brand_minimal.py": 5,
    "business_info_page.py": 6,
    "create_gallery_page.py": 1,
    "creative_wizard_pages.py": 4,
    "data_post_page.py": 4,
    "investment_profile_page.py": 4,
    "promotion_page.py": 1,
    "publishing_page.py": 1,
    "settings_page.py": 1,
    "brand_style_choice_page.py": 1,
    "whatsapp_page.py": 1,
}
#: screens whose page column was written by hand
_HAND_WRITTEN = (
    "brand_answers.py",
    "brand_kit_editor.py",
    "brand_minimal.py",
    "brand_proposal.py",
    "brand_style_choice_page.py",
    "business_info_page.py",
    "content_generator.py",
    "create_gallery_page.py",
    "creative_wizard_pages.py",
    "data_post_page.py",
    "investment_profile_page.py",
    "settings_page.py",
)


def _body() -> rx.Component:
    return layout.page_body(rx.text("x"), width="read")


def _frame(**kwargs: object) -> str:
    return str(steps.step_frame(rx.text("x"), head=rx.box(), foot=rx.box(), step=1, **kwargs))


def test_page_body_reads_only_when_asked() -> None:
    assert "q-body-read" in str(_body())
    assert "q-body-read" not in str(layout.page_body(rx.text("x")))


def test_step_frame_passes_the_width() -> None:
    assert "q-body-read" in _frame(width="read")
    assert "q-body-read" not in _frame()


def _evaluate(var: rx.Var, **values: object) -> object:
    """The Var's JavaScript run in Node, with each state var it reads taken from ``values``
    (``<state>__<var>``)."""
    source = str(var)
    states: dict[str, dict[str, object]] = {}
    for match in _STATE_REF.finditer(source):
        state, name = match.groups()
        full = match.group(0).split(".")[0]
        states.setdefault(full, {})[f"{name}_rx_state_"] = values[f"{state}__{name}"]
    prelude = "const pyAnd=(a,b)=>a&&b();const pyOr=(a,b)=>a||b();" + "".join(
        f"const {key}={json.dumps(value)};" for key, value in states.items()
    )
    script = f"{prelude}console.log(JSON.stringify({source}))"
    done = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(done.stdout)


needs_node = pytest.mark.skipif(_NODE is None, reason="Node is not installed")


@needs_node
@pytest.mark.parametrize(("width", "expected"), [("full", "base"), ("read", "base q-body-read")])
def test_the_width_may_be_a_var(width: str, expected: str) -> None:
    assert _evaluate(body_class("base", rx.Var.create(width))) == expected


def test_the_shell_pieces_take_a_var() -> None:
    width = rx.cond(rx.Var.create(True), "full", "read")
    assert str(body_class("q-settle q-page-body", width)) in str(layout.page_body(width=width))
    assert str(body_class("q-step-body q-page-body", width)) in _frame(width=width)


def _frame_width(monkeypatch: pytest.MonkeyPatch, module: object, build: str, *args) -> rx.Var:
    """The ``width`` the screen really hands its step frame."""
    seen: list[rx.Var] = []

    def fake(*_children: object, **kwargs: object) -> rx.Component:
        seen.append(kwargs["width"])
        return rx.fragment()

    monkeypatch.setattr(module, "step_frame", fake)
    getattr(module, build)(*args)
    assert len(seen) == 1
    return seen[0]


def _card_max(monkeypatch: pytest.MonkeyPatch, module: object, build: str, **kwargs) -> rx.Var:
    """The ``max_width`` the screen really hands the card around a step."""
    seen: list[rx.Var] = []

    def fake(*_children: object, **props: object) -> rx.Component:
        seen.append(props["max_width"])
        return rx.fragment()

    monkeypatch.setattr(module, "card", fake)
    getattr(module, build)(**kwargs)
    return seen[-1]


@needs_node
def test_the_card_of_the_logo_versions_ends_where_they_do(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    card_max = creative_wizard_pages._BRANDBOARD_CARD_MAX
    short = _card_max(monkeypatch, brand_minimal, "_step_card")
    base = {
        "brand_minimal_state__step": "logo",
        "brand_wizard_state__has_logo": "si",
        "brand_minimal_state__more_logo_versions": True,
    }
    assert _evaluate(short, **base) == card_max
    assert _evaluate(short, **base | {"brand_wizard_state__has_logo": "no"}) == "100%"
    for column, expected in (
        (creative_wizard_pages._BRANDBOARD_COLUMN_MAX, card_max),
        ("100%", "100%"),
        (creative_wizard_pages._RESULTS_COLUMN_MAX, "100%"),
    ):
        manual = _card_max(
            monkeypatch,
            creative_wizard_pages,
            "_frame_step",
            window=rx.fragment(),
            subtitle=rx.Var.create(""),
            column=rx.Var.create(column),
            first_step=rx.Var.create(False),
        )
        assert _evaluate(manual) == expected


@needs_node
def test_only_the_logo_versions_are_wide_in_the_short_wizard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    width = _frame_width(monkeypatch, brand_minimal, "_frame", rx.Var.create(False))
    base = {
        "brand_minimal_state__step": "logo",
        "brand_wizard_state__has_logo": "si",
        "brand_minimal_state__more_logo_versions": True,
    }
    assert _evaluate(width, **base) == "full"
    for change in (
        {"brand_minimal_state__step": "nombre"},
        {"brand_wizard_state__has_logo": "no"},
        {"brand_minimal_state__more_logo_versions": False},
    ):
        assert _evaluate(width, **base | change) == "read"


@needs_node
def test_only_the_logo_upload_is_wide_in_the_manual_wizard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    width = _frame_width(monkeypatch, creative_wizard_pages, "brand_manual_index")
    logo = creative_wizard_pages._M_LOGO_STEP

    def at(step: int, has_logo: str) -> object:
        return _evaluate(
            width, brand_wizard_state__step=step, brand_wizard_state__has_logo=has_logo
        )

    assert at(logo, "si") == "full"
    assert at(logo, "no") == "read"
    assert at(logo + 1, "si") == "read"


@needs_node
def test_the_wide_steps_of_the_connect_wizard(monkeypatch: pytest.MonkeyPatch) -> None:
    width = _frame_width(monkeypatch, creative_wizard_pages, "brand_connect_index")
    logo = creative_wizard_pages._LOGO_UPLOAD_STEP
    wide = {creative_wizard_pages._SORT_STEP, creative_wizard_pages.CONNECT_LAST}

    for step in range(creative_wizard_pages.CONNECT_LAST + 1):
        for has_logo in ("si", "no"):
            expected = "full" if step in wide or (step == logo and has_logo == "si") else "read"
            got = _evaluate(
                width,
                brand_connect_state__step=step,
                brand_wizard_state__has_logo=has_logo,
            )
            assert got == expected, (step, has_logo)


@needs_node
def test_only_the_gallery_step_of_publishing_is_wide(monkeypatch: pytest.MonkeyPatch) -> None:
    width = _frame_width(monkeypatch, publishing_page, "_assistant_frame")
    steps_of = publishing_page

    def at(step: str) -> object:
        values = {f"{name}__step_id": step for name in _states_of(width)}
        return _evaluate(width, **values)

    assert at(steps_of.STEP_WHAT) == "full"
    for step in (steps_of.STEP_ORDER, steps_of.STEP_REVIEW):
        assert at(step) == "read"


def _states_of(var: rx.Var) -> set[str]:
    return {match.group(1) for match in _STATE_REF.finditer(str(var))}


@needs_node
def test_the_wide_steps_of_a_promotion(monkeypatch: pytest.MonkeyPatch) -> None:
    width = _frame_width(monkeypatch, promotion_page, "_wizard", rx.fragment(), rx.fragment())

    def at(*, reviewed: bool = False, key: str = "", **form: object) -> object:
        return _evaluate(
            width,
            promotion_state__reviewed=reviewed,
            promotion_state__step_key=key,
            promotion_state__is_unpublished=form.pop("unpublished", True),
            promotion_state__form={"story": False, "media_kind": "image"} | form,
        )

    for key in ("story_media", "images", "products", "feed_video", "vertical_video"):
        assert at(key=key) == "full", key
    for key in ("source", "audience", "text", "budget"):
        assert at(key=key) == "read", key
    assert at(reviewed=True) == "full"
    assert at(reviewed=True, media_kind="carousel") == "read"
    assert at(reviewed=True, story=True) == "read"
    assert at(reviewed=True, unpublished=False) == "read"


def test_an_unknown_width_is_refused() -> None:
    with pytest.raises(ValueError):
        layout.page_body(width="narrow")


def test_the_css_holds_the_one_measure() -> None:
    assert "--q-read-max: 45rem;" in _CSS
    # doubled: a child with its own `max_width` prop (one class) cannot widen the column
    assert ".q-body-read.q-body-read > * { max-width: var(--q-read-max); }" in _CSS
    assert ".q-body-read ~ .q-step-slot" in _CSS
    assert T.READ_MAX == "var(--q-read-max)"


def _tree(name: str) -> ast.Module:
    return ast.parse((_APP / name).read_text())


def _asks_for_read(call: ast.Call) -> bool:
    """`width=` that is, or may be, "read" — or a parameter handed down."""
    name = getattr(call.func, "id", "")
    if name not in {"page_body", "step_frame"}:
        return False
    return any(
        keyword.arg == "width"
        and (
            "'read'" in ast.dump(keyword.value)
            or (isinstance(keyword.value, ast.Name) and keyword.value.id == "width")
        )
        for keyword in call.keywords
    )


@pytest.mark.parametrize("name", sorted(_SCREENS))
def test_the_screen_uses_the_option(name: str) -> None:
    calls = [node for node in ast.walk(_tree(name)) if isinstance(node, ast.Call)]
    assert sum(map(_asks_for_read, calls)) == _SCREENS[name]


#: from here on a width is a page column, not the size of a piece inside one
_COLUMN_REM = 30
#: the only widths of that size a screen may write, each for a step that needs the room
_ALLOWED = {
    "brand_style_choice_page.py": {"32rem"},  # the photo pair
    "content_generator.py": {"72rem"},  # the clip editor
    "creative_wizard_pages.py": {
        "min(100%, 58.25rem)",  # the four logo versions in a row
        "calc(58.25rem + 3.5rem + 2px)",  # and the card around them
        "62rem",  # Resultados and its ranking
    },
}


def _hand_widths(tree: ast.Module) -> list[tuple[int, str]]:
    """Every string written as a ``width``/``max_width`` or as a ``*_MAX``/``*_WIDTH``."""
    values: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg in ("width", "max_width"):
            values.append(node.value)
        elif isinstance(node, ast.Dict):
            values += [
                value
                for key, value in zip(node.keys, node.values)
                if isinstance(key, ast.Constant) and key.value in ("width", "max_width", "maxWidth")
            ]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(ast.unparse(one).endswith(("_MAX", "_WIDTH")) for one in targets):
                values.append(node.value)
    return [
        (leaf.lineno, leaf.value)
        for value in values
        for leaf in ast.walk(value)
        if isinstance(leaf, ast.Constant) and isinstance(leaf.value, str)
    ]


def _column_widths(tree: ast.Module) -> list[tuple[int, str]]:
    return [
        (line, text)
        for line, text in _hand_widths(tree)
        if any(float(size) >= _COLUMN_REM for size in re.findall(r"([\d.]+)rem", text))
    ]


def test_the_width_ban_sees_a_new_column() -> None:
    source = 'box(max_width="36rem")\n_X_WIDTH = "40rem"\nbox(width=cond(a, "46rem", "2rem"))'
    assert sorted(text for _, text in _column_widths(ast.parse(source))) == [
        "36rem",
        "40rem",
        "46rem",
    ]


@pytest.mark.parametrize("name", sorted({*_SCREENS, *_HAND_WRITTEN}))
def test_the_screen_writes_no_column_of_its_own(name: str) -> None:
    tree = _tree(name)
    allowed = _ALLOWED.get(name, set())
    assert [found for found in _column_widths(tree) if found[1] not in allowed] == []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "margin_x":
            assert not (isinstance(node.value, ast.Constant) and node.value.value == "auto")


#: where a screen may write the reading width by hand: inside a frame that is, or can be, full
_TOKEN_USES = {"brand_minimal.py": 1, "content_generator.py": 1, "creative_wizard_pages.py": 1}


@pytest.mark.parametrize("name", sorted({*_SCREENS, *_TOKEN_USES}))
def test_the_reading_token_does_not_replace_the_option(name: str) -> None:
    uses = [
        node
        for node in ast.walk(_tree(name))
        if isinstance(node, ast.Attribute) and node.attr == "READ_MAX"
    ]
    assert len(uses) == _TOKEN_USES.get(name, 0)
