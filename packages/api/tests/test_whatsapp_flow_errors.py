"""Spanish problems for the order form (m-25379648, WA-22b F-7). Pure."""

from __future__ import annotations

import inspect
import re
from typing import Any

import pytest

from qualify_api.whatsapp import flow_builder
from qualify_api.whatsapp.flow_builder import FlowSpecError, build_spec, load_default_spec
from qualify_api.whatsapp.flow_errors import (
    UNKNOWN_MESSAGE,
    FlowProblem,
    from_meta_errors,
    from_spec_error,
)

SPEC = load_default_spec()
#: The default form plus, as field 3 of step 1, a list the owner wrote.
CHOICE_SPEC = build_spec(
    {
        "screens": [
            {
                "title": "Pedido",
                "fields": [
                    {"kind": "product", "label": "Producto", "required": True},
                    {"kind": "quantity", "label": "Cantidad", "required": True},
                    {
                        "kind": "choice",
                        "label": "Salsa",
                        "required": True,
                        "options": ["Ajo", "Picante"],
                    },
                ],
            }
        ]
    }
)
#: No Meta code, id, English or internal name in anything the owner reads.
FORBIDDEN = re.compile(
    r"_|[0-9]{3}|\b(flow|error|property|value|invalid|json|screen|label|title|the|is)\b",
    re.IGNORECASE,
)


def _spec_codes() -> set[str]:
    """Every code `flow_builder` can raise, read from its source so a new one shows up here."""
    source = inspect.getsource(flow_builder)
    codes = set(re.findall(r'FlowSpecError\(\s*"(\w+)"', source))
    codes |= set(re.findall(r'(?<!_screen)_list\([^\n]*"(\w+)"', source))
    codes |= set(re.findall(r'"(duplicate_\w+)"', source))
    for suffix in re.findall(r'FlowSpecError\(f"\{what\}(\w+)"', source):
        codes |= {what + suffix for what in ("title", "label", "option")}
    return codes | {f"{kind}_missing" for kind in flow_builder._REQUIRED_KINDS}


#: Codes the owner cannot cause or act on in the editor.
INTERNAL = {
    "must_be_required",
    "not_an_object",
    "unknown_attribute",
    "unsupported_spec_version",
    "invalid_screen_id",
    "invalid_key",
    "owner_key_not_allowed",
    "unknown_kind",
    "required_not_boolean",
    "options_not_allowed",
    "duplicate_screen_id",
    "duplicate_key",
}


def test_title_too_long_is_the_exact_sentence() -> None:
    assert from_spec_error(FlowSpecError("title_too_long", 1)) == FlowProblem(
        "No pudimos preparar tu formulario: el título del paso 2 es muy largo", 1
    )


@pytest.mark.parametrize(
    ("error", "rest"),
    [
        (FlowSpecError("product_missing"), "falta el dato «Producto». Agrégalo a un paso"),
        (FlowSpecError("quantity_missing"), "falta el dato «Cantidad». Agrégalo a un paso"),
        (
            FlowSpecError("no_fields", 1),
            "el paso 2 está vacío. Agrega un dato o quita el paso",
        ),
        (FlowSpecError("no_screens"), "todavía no tiene pasos. Agrega el primero"),
    ],
)
def test_what_is_missing_says_what_to_add(error: FlowSpecError, rest: str) -> None:
    problem = from_spec_error(error)
    assert problem == FlowProblem(f"No pudimos preparar tu formulario: {rest}", error.screen)


@pytest.mark.parametrize("code", sorted(_spec_codes() | {"never_heard_of_it"}))
def test_every_spec_code(code: str) -> None:
    problem = from_spec_error(FlowSpecError(code, 1, 2))
    assert problem.needs_help == (code in INTERNAL | {"never_heard_of_it"})
    if problem.needs_help:
        assert problem == FlowProblem(UNKNOWN_MESSAGE, needs_help=True)
    else:
        assert (problem.screen, problem.field) == (1, 2)
    assert not FORBIDDEN.search(problem.message)


def _meta(error: Any, path: Any, message: Any = "Invalid value.") -> dict[str, Any]:
    return {"error": error, "message": message, "pointers": [{"path": path}]}


LONG = "Property 'x' should have at most 20 characters."


@pytest.mark.parametrize(
    ("item", "sentence", "screen", "field"),
    [
        (
            _meta("INVALID_PROPERTY_VALUE", "screens[0].title", LONG),
            "el título del paso 1",
            0,
            None,
        ),
        (
            _meta("X", "screens [0]. layout.children [1].label", LONG),
            "el nombre del dato 2 del paso 1 es muy largo",
            0,
            1,
        ),
        (
            _meta("X", "screens[0].layout.children[2].data-source[1].title", LONG),
            "una opción del dato 3 del paso 1 es muy larga",
            0,
            2,
        ),
        (
            _meta("MIN_ITEMS_REQUIRED", "screens[0].layout.children[2].data-source"),
            "no tiene opciones",
            0,
            2,
        ),
        (_meta("MAX_SCREENS_NUMBER", "screens[0].title"), "demasiados pasos", None, None),
    ],
)
def test_known_meta_errors(
    item: dict[str, Any], sentence: str, screen: int | None, field: int | None
) -> None:
    (problem,) = from_meta_errors([item], CHOICE_SPEC)
    assert sentence in problem.message and not problem.needs_help
    assert (problem.screen, problem.field) == (screen, field)


@pytest.mark.parametrize(
    "item",
    [
        "junk",
        None,
        {},
        {"error": ["x"], "message": {"a": 1}, "pointers": "nope"},
        {"pointers": [None, {"path": 7}]},
        _meta("INVALID_PROPERTY_VALUE", "screens[0].layout.children[0].type"),
        _meta("FLOW 131009 <script>", "screens[99].title", LONG),
        _meta("X", f"screens[{'9' * 5000}].title", LONG),
        # The footer is not a field.
        _meta("X", "screens[0].layout.children[4].label", LONG),
        _meta("MAX_OPT_IN_PER_SCREEN", None),
        {"error": "Meta says 190", "message": "Flow id 1234567890 is invalid"},
    ],
)
def test_unknown_or_hostile_meta_errors_ask_for_help(item: Any) -> None:
    (problem,) = from_meta_errors([item], SPEC)
    assert problem == FlowProblem(UNKNOWN_MESSAGE, needs_help=True)


@pytest.mark.parametrize("error", ["X", "MIN_ITEMS_REQUIRED"])
@pytest.mark.parametrize("path", ["data-source[0].title", "data-source"])
def test_options_we_wrote_are_not_the_owners_to_fix(error: str, path: str) -> None:
    # Field 3 of the default form is `delivery`.
    item = _meta(error, f"screens[0].layout.children[2].{path}", LONG)
    assert from_meta_errors([item], SPEC) == [FlowProblem(UNKNOWN_MESSAGE, needs_help=True)]


def test_unknown_errors_collapse_into_one_and_no_errors_is_empty() -> None:
    assert from_meta_errors([], SPEC) == []
    items = ["a", _meta("X", "screens[0].title"), _meta("Y", "screens[0].layout.children[1]")]
    assert from_meta_errors(items, SPEC) == [FlowProblem(UNKNOWN_MESSAGE, needs_help=True)]
