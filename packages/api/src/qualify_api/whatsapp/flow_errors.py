"""Why the order form could not be prepared, in Spanish for the owner (m-25379648, WA-22b F-7).

Pure. Two sources: `FlowSpecError` (our compiler's checks) and Meta's `validation_errors`
as `FlowService` stores them. Every sentence is built from the constants here plus 1-based
positions: no code, id or text from Meta (or from the spec) is ever interpolated.

[DOC] `validation_errors[{error, error_type, message, …, pointers[{path, …}]}]`, path like
`screens[0].layout.children[0].type` (guides/flowsapi and reference/error-codes). Meta
documents no `error` code for a text over its character limit, so that case is read from the
message and the path: an assumption, unverified live. Anything unmatched asks for help.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from qualify_api.whatsapp.flow_builder import (
    MAX_OPTINS_PER_SCREEN,
    MAX_OPTIONS,
    FlowSpecError,
    FormSpec,
)

UNKNOWN_MESSAGE: Final = "Algo no cuadró al preparar tu formulario. Escríbenos y lo revisamos"
NOTHING_ON_SALE_MESSAGE: Final = (
    "No encontramos productos a la venta en tu Galería. Agrega uno, o revisa que «Disponibles» "
    "no esté en 0, y vuelve a probar."
)
#: The number's token no longer works: only we can connect it again.
DISCONNECTED_MESSAGE: Final = (
    "Tu WhatsApp está desconectado y por eso no pudimos preparar tu formulario. "
    "Escríbenos y lo reconectamos"
)
#: How every problem the owner can fix starts; a list of several drops it.
PREFIX: Final = "No pudimos preparar tu formulario: "

# `{s}` is the step and `{f}` the field, both 1-based. A `FlowSpecError` code absent here is
# one the owner cannot cause or fix in the editor, so it asks for help.
_TEMPLATES: Final = {
    "no_screens": "todavía no tiene pasos. Agrega el primero",
    "no_fields": "el paso {s} está vacío. Agrega un dato o quita el paso",
    "product_missing": "falta el dato «Producto». Agrégalo a un paso",
    "quantity_missing": "falta el dato «Cantidad». Agrégalo a un paso",
    "too_many_screens": "tu formulario tiene demasiados pasos. Une dos pasos",
    "too_many_fields": "el paso {s} tiene demasiados datos. Empieza un paso nuevo o quita uno",
    "too_many_checkboxes": (
        f"el paso {{s}} tiene más de {MAX_OPTINS_PER_SCREEN} casillas. "
        "Quita una o pásala a otro paso"
    ),
    "title_missing": "falta el título del paso {s}",
    "title_too_long": "el título del paso {s} es muy largo",
    "title_reserved_chars": "quita «${{» y «`» del título del paso {s}",
    "label_missing": "falta el nombre del dato {f} del paso {s}",
    "label_too_long": "el nombre del dato {f} del paso {s} es muy largo",
    "label_reserved_chars": "quita «${{» y «`» del nombre del dato {f} del paso {s}",
    "option_missing": "hay una opción vacía en el dato {f} del paso {s}",
    "option_too_long": "una opción del dato {f} del paso {s} es muy larga",
    "option_reserved_chars": "quita «${{» y «`» de las opciones del dato {f} del paso {s}",
    "options_missing": "el dato {f} del paso {s} no tiene opciones. Escribe al menos una",
    "too_many_options": (
        f"el dato {{f}} del paso {{s}} tiene más de {MAX_OPTIONS} opciones. Quita algunas"
    ),
    "duplicate_option": "el dato {f} del paso {s} tiene dos opciones iguales. Deja una",
    "duplicate_kind": "el dato {f} del paso {s} está repetido. Deja solo uno",
}

_PATH: Final = re.compile(r"screens\[([0-9]{1,4})\](?:\.layout\.children\[([0-9]{1,4})\])?(.*)")
_TOO_LONG: Final = re.compile(
    r"too long|^(?=.*\b(?:characters?|length)\b)(?=.*\b(?:at most|max|maximum|exceeds?|"
    r"longer|no more than)\b)",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class FlowProblem:
    """`screen` / `field` are 0-based positions in the spec, `None` when not one.
    `needs_help`: the UI offers «Pedir ayuda 1:1»."""

    message: str
    screen: int | None = None
    field: int | None = None
    needs_help: bool = False


def _problem(code: str | None, screen: int | None, field: int | None) -> FlowProblem:
    template = _TEMPLATES.get(code or "")
    if (
        template is None
        or ("{s}" in template and screen is None)
        or ("{f}" in template and field is None)
    ):
        # No position: we do not know what is wrong there, and repeats collapse into one.
        return FlowProblem(UNKNOWN_MESSAGE, needs_help=True)
    text = template.format(
        s=None if screen is None else screen + 1, f=None if field is None else field + 1
    )
    return FlowProblem(PREFIX + text, screen, field)


def from_spec_error(error: FlowSpecError) -> FlowProblem:
    return _problem(error.code, error.screen, error.field)


def _locate(item: dict[str, Any], spec: FormSpec) -> tuple[int | None, int | None, str]:
    """(screen, field, rest of the path) of the first pointer that is inside the spec."""
    pointers = item.get("pointers")
    for pointer in pointers if isinstance(pointers, list) else []:
        path = pointer.get("path") if isinstance(pointer, dict) else None
        if not isinstance(path, str):
            continue
        # Meta's docs also write it spaced: `screens [0]. layout.children [0].type`.
        match = _PATH.match("".join(path.split()))
        if match is None or int(match[1]) >= len(spec.screens):
            continue
        screen = int(match[1])
        if match[2] is None:
            return screen, None, match[3]
        # The compiler emits the fields in order and then the footer, which is not a field.
        child = int(match[2])
        if child < len(spec.screens[screen].fields):
            return screen, child, match[3]
        return screen, None, ""
    return None, None, ""


def _code(error: str, message: str, kind: str | None, rest: str) -> str | None:
    """The `_TEMPLATES` key for one of Meta's errors, `None` if it is not one we know."""
    if error == "MAX_SCREENS_NUMBER":
        return "too_many_screens"
    if error == "MAX_OPT_IN_PER_SCREEN":
        return "too_many_checkboxes"
    if kind is None:  # not a field
        what = "title" if rest == ".title" else None
    elif rest in (".label", ".title"):
        what = "label" if rest == ".label" else None
    # Only a `choice` has options the owner wrote; the others are our constants.
    elif kind != "choice":
        return None
    else:
        what = "option" if re.fullmatch(r"\.data-source\[[0-9]+\]\.title", rest) else None
    if what and _TOO_LONG.search(message):
        return f"{what}_too_long"
    if what and error == "MIN_CHARS_REQUIRED":
        return f"{what}_missing"
    if error == "MIN_ITEMS_REQUIRED" and kind == "choice" and rest == ".data-source":
        return "options_missing"
    return None


def from_meta_errors(errors: Sequence[Any], spec: FormSpec) -> list[FlowProblem]:
    """Meta's stored `validation_errors` for the Flow compiled from `spec` → one problem per
    distinct sentence and position, in Meta's order. No errors → `[]`."""
    problems: list[FlowProblem] = []
    for item in errors:
        item = item if isinstance(item, dict) else {}
        screen, field, rest = _locate(item, spec)
        error, message = item.get("error"), item.get("message")
        kind = None if field is None else spec.screens[screen].fields[field].kind
        code = _code(
            error if isinstance(error, str) else "",
            message if isinstance(message, str) else "",
            kind,
            rest,
        )
        if code == "too_many_screens":  # about the whole form
            screen = field = None
        problems.append(_problem(code, screen, field))
    return list(dict.fromkeys(problems))
