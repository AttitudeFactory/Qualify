"""«¿Qué quieres cambiar?» by the map (m-25434965): the words of each answer, the list of what
changed, and the way of a `MenuEdit` into the editor's form. Pure."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final

from qualify_api.whatsapp.menus.edit import Pointing, Refusal, pointing_at
from qualify_api.whatsapp.menus.edit_ai import MAX_REQUEST_CHARS, MenuEdit, Why
from qualify_api.whatsapp.menus.starter import _texts, find_gaps

from .menu_map_vm import LOOSE_SHORT
from .whatsapp_menu_edit_vm import (
    LOST_START,
    NOW_STARTS,
    REFUSED,
    _exit,
    _listed,
    _ways,
)
from .whatsapp_menu_route import LOOSE_PUBLISHED
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_TEXT,
    NONE_VALUE,
    MenuForm,
    NodeForm,
    OptionForm,
    _node_payload,
    form_to_payload,
    new_node,
    node_labels,
)

TITLE: Final = "¿Qué quieres cambiar?"
HELP: Final = "Pídelo con tus palabras. Lo hace una IA: revísalo antes de guardar."
EXAMPLE: Final = "Ej.: agrega al inicio la opción Domicilios"
SEND: Final = "Hacer el cambio"
CANCEL: Final = "Cancelar"
UNDO: Final = "Deshacer"
YES: Final = "Quitar"
NO: Final = "No quitar"
#: Of each step in the map.
CHANGED: Final = "Cambiado"
NEW: Final = "Nuevo"

WORKING: Final = "Haciendo el cambio. Puedes seguir mirando tu menú."
WORKING_SLOW: Final = (
    "Está tardando más de lo normal. Puedes esperar o cancelar; lo que escribiste sigue aquí."
)
DONE: Final = "Listo, hicimos el cambio. Revísalo y guárdalo si te gusta."
UNDONE: Final = "Deshicimos el cambio. Tu menú quedó como estaba antes de pedirlo."
CANCELLED: Final = "Cancelamos el cambio. Tu menú sigue igual."
KEPT: Final = "No quitamos nada. Tu menú sigue igual."
STALE: Final = (
    "Tu menú cambió mientras tanto y no lo tocamos. Toca «Hacer el cambio» para pedirlo de nuevo."
)
LEFT: Final = (
    "Saliste del mapa y no hicimos el cambio. Toca «Hacer el cambio» para pedirlo de nuevo."
)
FAILED: Final = (
    "No pudimos hacer el cambio. Tu menú sigue igual y lo que escribiste también."
    " Vuelve a intentarlo en un momento."
)
GONE: Final = "Este menú ya no existe. Vuelve a cargar la página."
NO_SESSION: Final = "Tu sesión se cerró y no cambiamos nada. Vuelve a iniciar sesión."

_SAME: Final = " Tu menú sigue igual."
_OTHER_WORDS: Final = "No pudimos hacer ese cambio. Escríbelo de otra forma, un cambio a la vez."
WHY: Final[dict[Why, str]] = {
    Why.EMPTY: "Escribe qué quieres cambiar.",
    Why.TOO_LONG: (
        f"Tu pedido es muy largo. Escribe menos de {MAX_REQUEST_CHARS} letras o pide menos cambios."
    ),
    Why.MENU_TOO_LARGE: (
        "Tu menú es muy grande para cambiarlo así. Elige el paso en el mapa y toca «Editar»."
    ),
    Why.NOT_UNDERSTOOD: (
        "No entendimos qué quieres cambiar. Escribe en qué paso y cómo debe quedar." + _SAME
    ),
    Why.WHICH_ONE: (
        "Tu pedido puede ser de más de un paso u opción. Escribe el nombre del que quieres cambiar."
        + _SAME
    ),
    Why.NOT_IN_MENU: (
        "Eso que nombras no está en tu menú. Escribe el nombre como lo ves en el mapa." + _SAME
    ),
    Why.NOT_SUPPORTED: (
        "Eso no lo podemos hacer aquí. Puedes pedir cambios en los textos, las opciones y los"
        " pasos." + _SAME
    ),
    Why.MENU_FULL: (
        "Ahí no cabe otra opción. Pide quitar una primero o ponerla en otro paso." + _SAME
    ),
    Why.OFF_TOPIC: (
        "Aquí solo cambiamos tu menú. Escribe qué paso u opción quieres cambiar." + _SAME
    ),
    Why.NOT_APPLIED: _OTHER_WORDS + _SAME,
    Why.BREAKS_MENU: (
        "Con ese cambio tu menú quedaría con errores. Pídelo de otra forma o toca «Editar» en el"
        " paso." + _SAME
    ),
    Why.NO_CHANGE: "Tu menú ya está así: no hubo nada que cambiar.",
}
#: What the owner cannot fix: the names are the ones of the answer, not theirs.
_NOT_THEIRS: Final = frozenset(
    {
        Refusal.STEP_GONE,
        Refusal.EXIT_GONE,
        Refusal.TARGET_GONE,
        Refusal.KIND_UNKNOWN,
        Refusal.REF_REPEATED,
        Refusal.TEXT_EMPTY,
    }
)

REMOVES_ONE: Final = "Este cambio quita {names}. " + LOOSE_PUBLISHED
REMOVES_MANY: Final = (
    "Este cambio quita {names}."
    " Si los quitas, los botones de mensajes viejos de esos pasos dejan de funcionar."
)

ROW_CHANGED: Final = "changed"
ROW_ADDED: Final = "added"
ROW_REMOVED: Final = "removed"
ROW_START: Final = "start"
ROW_GAP: Final = "gap"
ROW_LOOSE: Final = "loose"
ROW_UNREACHED: Final = "unreached"
#: What is left for the owner to do.
PENDING: Final = frozenset({ROW_GAP, ROW_LOOSE, ROW_UNREACHED})
_WORD: Final = {
    ROW_CHANGED: CHANGED,
    ROW_ADDED: NEW,
    ROW_REMOVED: "Quitado",
    ROW_START: "Inicio",
    ROW_GAP: "Falta un dato",
    ROW_LOOSE: "Sin destino",
    ROW_UNREACHED: LOOSE_SHORT,
}
_WELCOME: Final = "la bienvenida"
_TO_CHOOSE: Final = ("Falta elegir", "qué pasa si seguimos sin entender")
_EXITS_SHOWN: Final = 3


@dataclass(frozen=True)
class AskRowVM:
    kind: str
    word: str
    text: str
    step: str = ""  # its id; "" is the menu, or the welcome
    gap: str = ""


@dataclass(frozen=True)
class AskAnswerVM:
    #: "" | "done" | "no" (nothing changed) | "ask" (a question) | "undone"
    state: str = ""
    text: str = ""
    summary: str = ""
    rows: list[AskRowVM] = field(default_factory=list)
    turn: int = 0  # of the question


NO_ANSWER: Final = AskAnswerVM()


def said(text: str, state: str = "no") -> AskAnswerVM:
    return AskAnswerVM(state=state, text=text)


def refused_words(words: str) -> str:
    """Why these words are not sent, or ""."""
    if not words:
        return WHY[Why.EMPTY]
    return WHY[Why.TOO_LONG] if len(words) > MAX_REQUEST_CHARS else ""


def why_text(edit: MenuEdit) -> str:
    refusal = edit.refusal
    if edit.why is Why.NOT_APPLIED and refusal is not None and refusal not in _NOT_THEIRS:
        return REFUSED[refusal] + _SAME
    return WHY[edit.why or Why.NOT_APPLIED]


# -- the draft → the form ------------------------------------------------------------------

#: Field of the draft → field of the form, where they are not called the same.
_FIELD: Final = {"prompt": "body", "message": "body", "field": "field_name", "cta": "button_label"}


def _options(node: NodeForm, step: Mapping[str, Any]) -> list[OptionForm]:
    if node.kind == KIND_BUTTONS:
        rows = [(o, o["label"], "", "") for o in step["options"]]
    else:
        rows = [
            (row, row["title"], section["title"], row.get("description") or "")
            for section in step["sections"]
            for row in section["rows"]
        ]
    had = {o.option_id.strip(): o for o in reversed(node.options)}
    out = []
    for row, label, section, description in rows:
        old = had.get(row["id"])
        if old is None:
            out.append(OptionForm(row["id"], label, description, row["next"] or "", section))
        else:  # what the draft writes in another way stays as the owner typed it
            out.append(replace(old, label=label, next=row["next"] or ""))
    return out


def _patched(node: NodeForm, step: Mapping[str, Any]) -> NodeForm:
    """`node` with what `step` says otherwise."""
    was = _node_payload(node)[0]
    changes: dict[str, Any] = {}
    for key, value in step.items():
        if was.get(key) == value:
            continue
        if key in ("options", "sections"):
            changes["options"] = _options(node, step)
        else:
            empty = NONE_VALUE if node.kind == KIND_TEXT and key == "next" else ""
            changes[_FIELD.get(key, key)] = value or empty
    return replace(node, **changes)


def _bare(value: Any) -> Any:
    """Without what is empty: a new step leaves it out."""
    if isinstance(value, Mapping):
        return {k: _bare(v) for k, v in value.items() if v is not None}
    return [_bare(v) for v in value] if isinstance(value, list | tuple) else value


def asked_form(form: MenuForm, edit: MenuEdit) -> MenuForm | None:
    """`form` with the change, and nothing else of it touched; None when the form cannot hold
    exactly that draft."""
    steps = edit.draft["nodes"]
    left = set(edit.changed)
    gone = set(edit.removed)
    nodes = []
    for node in form.nodes:
        step_id = node.node_id.strip()
        if step_id in gone:
            gone.discard(step_id)
        elif step_id in left:
            left.discard(step_id)
            nodes.append(_patched(node, steps[step_id]))
        else:
            nodes.append(node)
    for step_id in edit.added:
        step = steps[step_id]
        nodes.append(_patched(new_node(step["kind"], step_id, step.get("title") or ""), step))
    changed = replace(form, nodes=nodes)
    if edit.welcome_changed:
        changed = replace(changed, welcome=(edit.draft.get("entry") or {}).get("welcome") or "")
    if edit.start_changed:
        changed = replace(changed, start_node=edit.draft.get("start_node") or "")
    return changed if _bare(form_to_payload(changed)) == _bare(edit.draft) else None


# -- what is said of it --------------------------------------------------------------------


def _names(form: MenuForm) -> dict[str, str]:
    out: dict[str, str] = {}
    for node, name in zip(form.nodes, node_labels(form.nodes), strict=True):
        out.setdefault(node.node_id.strip(), f"«{name}»")
    return out


def marks(edit: MenuEdit) -> dict[str, str]:
    """Step id → its word in the map."""
    return {**dict.fromkeys(edit.changed, CHANGED), **dict.fromkeys(edit.added, NEW)}


def question(form: MenuForm, removed: Sequence[str]) -> str:
    """Before taking steps out that customers may still have in their chat."""
    names = _names(form)
    said = REMOVES_ONE if len(removed) == 1 else REMOVES_MANY
    return said.format(names=_listed([names[step] for step in removed]))


def _loose(step: str, lost: Pointing, form: MenuForm) -> list[AskRowVM]:
    def row(text: str) -> AskRowVM:
        return AskRowVM(ROW_LOOSE, _WORD[ROW_LOOSE], text, step)

    names = _names(form)
    nodes = {n.node_id.strip(): n for n in reversed(form.nodes)}
    rows = [row(f"«{_exit(nodes[at], exit_)[0]}», en {names[at]}") for at, exit_ in lost.exits]
    if len(rows) > _EXITS_SHOWN:
        rows = [row(f"{len(rows)} opciones")]
    ways = [
        _ways(way, found, len(found) <= _EXITS_SHOWN)
        for way in ("keywords", "ice_breakers", "commands")
        if (found := getattr(lost, way))
    ]
    if lost.start:
        ways.insert(0, LOST_START)
    if ways:
        rows.append(row(_listed(ways)))
    if lost.fallback:
        rows.append(AskRowVM(ROW_LOOSE, *_TO_CHOOSE, step))
    return rows


def rows(before: MenuForm, after: MenuForm, edit: MenuEdit) -> list[AskRowVM]:
    """What changed, by the names the owner sees, and then what is left to do."""
    names, was = _names(after), _names(before)

    def row(kind: str, text: str, step: str = "", gap: str = "") -> AskRowVM:
        return AskRowVM(kind, _WORD[kind], text, step, gap)

    start = after.start_node.strip()
    out = [
        *([row(ROW_CHANGED, _WELCOME)] if edit.welcome_changed else []),
        *(row(ROW_CHANGED, names[i], i) for i in edit.changed),
        *(row(ROW_ADDED, names[i], i) for i in edit.added),
        *(row(ROW_REMOVED, was[i], i) for i in edit.removed),
    ]
    if edit.start_changed and start in names:
        out.append(row(ROW_START, NOW_STARTS.format(step=names[start][1:-1]), start))
    for step, lost in edit.loose.items():
        out += _loose(step, lost, after)
    out += [row(ROW_UNREACHED, names[i], i) for i in edit.unreached]
    for gap in edit.gaps:
        place = _WELCOME if gap.node_id is None else names[gap.node_id]
        out += [
            row(ROW_GAP, f"[{name}], en {place}", gap.node_id or "", name) for name in gap.names
        ]
    return out


def still_pending(
    listed: Sequence[AskRowVM], form: MenuForm, unreached: Sequence[str]
) -> list[AskRowVM]:
    """`listed` without what the owner has already done in `form`."""
    if not any(r.kind in PENDING for r in listed):
        return list(listed)
    draft = form_to_payload(form)

    def waits(row: AskRowVM) -> bool:
        if row.kind == ROW_UNREACHED:
            return row.step in unreached
        if row.kind == ROW_LOOSE:
            return pointing_at(draft, row.step) != Pointing()
        if row.kind == ROW_GAP:
            shown = draft["nodes"].get(row.step) if row.step else form.welcome
            return any(row.gap in find_gaps(text) for text in _texts(shown))
        return True

    return [r for r in listed if waits(r)]


__all__ = [
    "NO_ANSWER",
    "AskAnswerVM",
    "AskRowVM",
    "asked_form",
    "marks",
    "question",
    "refused_words",
    "rows",
    "said",
    "still_pending",
    "why_text",
]
