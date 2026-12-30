"""«¿Qué quieres cambiar?» by the map (m-25434965): the words of each answer, the list of what
changed, and the way of a `MenuEdit` into the editor's form. Pure."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final

from qualify_api.whatsapp.menus.edit import Pointing, Refusal, RemoveStep, pointing_at
from qualify_api.whatsapp.menus.edit_ai import MAX_REQUEST_CHARS, MenuEdit, Why
from qualify_api.whatsapp.menus.starter import _texts, find_gaps

from .menu_map_vm import GO_PUBLISH, LOOSE_SHORT
from .whatsapp_menu_edit_vm import (
    LOST_START,
    NOW_STARTS,
    REFUSED,
    _exit,
    _listed,
    _ways,
)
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
_UNSAVED: Final = "Hicimos el cambio, pero todavía no está guardado. "
#: Nothing left; something in `[ ]`, which is saved but not published; an error, which is not saved.
DONE: Final = _UNSAVED + f"Revísalo y toca «{GO_PUBLISH}»."
DONE_GAPS: Final = _UNSAVED + "Completa lo que está entre [ ] para poder publicar."
DONE_BLOCKED: Final = _UNSAVED + "Para guardarlo, completa lo que falta."
TO_DO: Final = "Te falta completar:"
#: Said by the reader after each change by hand; the list is on screen.
LEFT_NONE: Final = "Ya no falta nada por completar."
LEFT_ONE: Final = "Queda 1 cosa por completar."
LEFT_MANY: Final = "Quedan {n} cosas por completar."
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

REMOVES_ONE: Final = (
    "¿Quitamos {names}? Los botones de ese paso en mensajes viejos dejarán de funcionar."
)
REMOVES_MANY: Final = (
    "¿Quitamos {names}? Los botones de esos pasos en mensajes viejos dejarán de funcionar."
)
#: With other changes in the same request: a no leaves them out too.
OR_NOTHING_ONE: Final = " Si no lo quitas, no hacemos ningún cambio."
OR_NOTHING_MANY: Final = " Si no los quitas, no hacemos ningún cambio."

ROW_CHANGED: Final = "changed"
ROW_ADDED: Final = "added"
ROW_REMOVED: Final = "removed"
ROW_START: Final = "start"
ROW_PENDING: Final = "pending"  # what is left for the owner to do
_REMOVED: Final = "Quitado"
_START: Final = "Inicio"
_WELCOME: Final = "la bienvenida"
_LEADS: Final = "Falta elegir a dónde lleva"
_LEAD: Final = "Falta elegir a dónde llevan"
_CHOOSE: Final = "Falta elegir"
_FALLBACK: Final = "qué pasa si seguimos sin entender"
_EXITS_SHOWN: Final = 3


@dataclass(frozen=True)
class AskRowVM:
    kind: str
    word: str
    text: str


@dataclass(frozen=True)
class AskChange:
    """What a change of the AI did, as it was: the list is made from it again for each draft, so
    that what is undone comes back."""

    summary: str
    welcome: bool
    start: str  # the new first step, or ""
    changed: tuple[str, ...]
    added: tuple[str, ...]
    removed: Mapping[str, str]  # id → its name, which only the draft before has
    loose: tuple[str, ...]  # removed steps that something led to
    unreached: tuple[str, ...]
    gaps: tuple[tuple[str, tuple[str, ...]], ...]  # (step, or "" for the welcome; names)


@dataclass(frozen=True)
class AskAnswerVM:
    #: "" | "done" | "no" (it could not be done) | "kept" (nothing changed, and nothing is wrong)
    #: | "ask" (a question) | "undone"
    state: str = ""
    text: str = ""
    summary: str = ""
    pending: list[AskRowVM] = field(default_factory=list)
    rows: list[AskRowVM] = field(default_factory=list)
    left: int = 0  # things in `pending`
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


def refused(edit: MenuEdit) -> AskAnswerVM:
    return said(why_text(edit), "kept" if edit.why is Why.NO_CHANGE else "no")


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


def question(form: MenuForm, warned: Sequence[str], edit: MenuEdit) -> str:
    """Before taking steps out that customers may still have in their chat."""
    names = _names(form)
    one = len(warned) == 1
    text = (REMOVES_ONE if one else REMOVES_MANY).format(names=_listed([names[i] for i in warned]))
    if all(isinstance(a, RemoveStep) and a.step_id in warned for a in edit.actions):
        return text
    return text + (OR_NOTHING_ONE if one else OR_NOTHING_MANY)


def change_of(before: MenuForm, edit: MenuEdit) -> AskChange:
    was = _names(before)
    return AskChange(
        summary=edit.summary,
        welcome=edit.welcome_changed,
        start=(edit.draft.get("start_node") or "") if edit.start_changed else "",
        changed=edit.changed,
        added=edit.added,
        removed={i: was[i] for i in edit.removed},
        loose=tuple(edit.loose),
        unreached=edit.unreached,
        gaps=tuple((gap.node_id or "", gap.names) for gap in edit.gaps),
    )


def _loose(lost: Pointing, form: MenuForm, names: Mapping[str, str]) -> tuple[list[AskRowVM], int]:
    """What still leads to a removed step, and how many things that is."""

    def row(word: str, text: str) -> AskRowVM:
        return AskRowVM(ROW_PENDING, word, text)

    nodes = {n.node_id.strip(): n for n in reversed(form.nodes)}
    exits = [f"«{_exit(nodes[at], exit_)[0]}», en {names[at]}" for at, exit_ in lost.exits]
    if len(exits) > _EXITS_SHOWN:
        rows = [row(_LEAD, f"{len(exits)} opciones")]
    else:
        rows = [row(_LEADS, text) for text in exits]
    if lost.start:
        rows.append(row(_CHOOSE, LOST_START))
    count = len(exits) + lost.start + lost.fallback
    for way in ("keywords", "ice_breakers", "commands"):
        if found := getattr(lost, way):
            count += len(found)
            text = _ways(way, found, len(found) <= _EXITS_SHOWN)
            rows.append(row(_LEADS if len(found) == 1 else _LEAD, text))
    if lost.fallback:
        rows.append(row(_CHOOSE, _FALLBACK))
    return rows, count


def done(
    change: AskChange,
    form: MenuForm,
    unreached: Collection[str],
    *,
    blocked: bool,
    gaps: bool,
) -> AskAnswerVM:
    """The list, for the draft on screen: first what is left to do, one line per step, and then
    what changed, one line per kind. A step that is gone is not listed. `blocked`: the draft has
    errors, so it cannot be saved; `gaps`: something in `[ ]`, so it cannot be published."""
    names, draft = _names(form), form_to_payload(form)
    pending: list[AskRowVM] = []
    left = 0
    for step, found in change.gaps:
        shown = draft["nodes"].get(step) if step else form.welcome
        still = {name for text in _texts(shown) for name in find_gaps(text)}
        if missing := [f"[{name}]" for name in found if name in still]:
            place = names[step] if step else _WELCOME.capitalize()
            pending.append(AskRowVM(ROW_PENDING, place, _listed(missing)))
            left += len(missing)
    for step in change.loose:
        rows, count = _loose(pointing_at(draft, step), form, names)
        pending += rows
        left += count
    if alone := [names[i] for i in change.unreached if i in names and i in unreached]:
        pending.append(AskRowVM(ROW_PENDING, LOOSE_SHORT, _listed(alone)))
        left += len(alone)

    changed = [_WELCOME] if change.welcome else []
    changed += [names[i] for i in change.changed if i in names]
    kinds = (
        (ROW_CHANGED, CHANGED, changed),
        (ROW_ADDED, NEW, [names[i] for i in change.added if i in names]),
        (ROW_REMOVED, _REMOVED, [name for i, name in change.removed.items() if i not in names]),
    )
    rows = [AskRowVM(kind, word, _listed(found)) for kind, word, found in kinds if found]
    if change.start and change.start in names and form.start_node.strip() == change.start:
        rows.append(AskRowVM(ROW_START, _START, NOW_STARTS.format(step=names[change.start][1:-1])))
    text = DONE_BLOCKED if blocked else DONE_GAPS if gaps else DONE
    return AskAnswerVM("done", text, change.summary, pending, rows, left)


def spoken(answer: AskAnswerVM) -> str:
    """All of it, for the reader: once, when it arrives."""

    def lines(rows: Sequence[AskRowVM]) -> list[str]:
        return [f"{row.word}: {row.text}".removesuffix(".") + "." for row in rows]

    pending = [TO_DO, *lines(answer.pending)] if answer.pending else []
    return " ".join(filter(None, [answer.text, answer.summary, *pending, *lines(answer.rows)]))


def left_text(left: int) -> str:
    return LEFT_MANY.format(n=left) if left > 1 else LEFT_ONE if left else LEFT_NONE


__all__ = [
    "NO_ANSWER",
    "AskAnswerVM",
    "AskChange",
    "AskRowVM",
    "asked_form",
    "change_of",
    "done",
    "left_text",
    "marks",
    "question",
    "refused",
    "refused_words",
    "said",
    "spoken",
    "why_text",
]
