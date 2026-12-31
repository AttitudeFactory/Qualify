"""The bridge between the editor's draft and `qualify_api.whatsapp.menus.edit` (m-25434835,
m-25434836), and what the screen says of each change. Pure.

The action works on the definition JSON; the form also holds what the JSON leaves out (the fields
of the other kinds, rows without a word, spaces). So only the destination the action names comes
back, or the new step: nothing the owner typed takes the trip."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace
from typing import Any, Final

from qualify_api.whatsapp.menus.edit import (
    FINAL,
    Action,
    AddStep,
    Connect,
    Disconnect,
    Refusal,
    RemoveStep,
    SetStart,
    apply_actions,
    cuts,
    exit_slots,
    pointing_at,
)
from qualify_api.whatsapp.menus.schema import (
    ORDER_ADD_MORE_ID,
    ORDER_CANCEL_ID,
    ORDER_CONFIRM_ID,
)

from .whatsapp_menu_route import (
    EXIT_AFTER,
    EXIT_PRODUCT_PICKED,
)
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    NONE_VALUE,
    MenuForm,
    NodeForm,
    excerpt,
    form_to_payload,
    new_node,
    new_option,
    node_labels,
)

NOW_LEADS: Final = "Ahora «{exit}» lleva a «{step}»."
BEFORE_LED: Final = " Antes llevaba a «{step}»."
ALREADY_LEADS: Final = "«{exit}» ya lleva a «{step}»."
NOW_ENDS: Final = "Ahora la conversación termina en «{step}»."
ALREADY_ENDS: Final = "La conversación ya termina en «{step}»."
NOW_STARTS: Final = "Ahora tu menú empieza en «{step}»."
BEFORE_STARTED: Final = " Antes empezaba en «{step}»."
ALREADY_STARTS: Final = "Tu menú ya empieza en «{step}»."
UNNAMED_EXIT: Final = "Opción sin nombre"

#: Adding and removing (m-25434836).
NOW_COMPLETE: Final = "Completa este paso y elige a dónde lleva."
NOW_COMPLETE_FINAL: Final = "Completa este paso."
CUTS: Final = "Este paso termina la conversación: «{step}» puede quedar sin conectar."
REMOVED: Final = "Quitaste «{step}»."
LOST_ONE: Final = " 1 opción quedó sin destino."
LOST_MANY: Final = " {n} opciones quedaron sin destino."
#: What else led to it, with the names of «Entrada»: `{also}` is «También» after the options.
LOST_ENTRY: Final = " {also}quedó sin destino {names}."
LOST_ENTRIES: Final = " {also}quedaron sin destino {names}."
LOST_START: Final = "el paso inicial"
LOST_FALLBACK: Final = " Falta elegir qué pasa si seguimos sin entender."
#: Over so many names, how many of each: the message has to fit beside the map.
_LOST_SHOWN, _LOST_CHARS = 3, 28
#: Field of `Pointing`: how each name is written, then one, one without a name, several by name
#: and how many.
_WAYS: Final = {
    "keywords": (
        "«{}»",
        "la palabra clave {}",
        "una palabra clave sin texto",
        "las palabras clave {}",
        "{} palabras clave",
    ),
    "ice_breakers": (
        "«{}»",
        "la pregunta inicial {}",
        "una pregunta inicial sin texto",
        "las preguntas iniciales {}",
        "{} preguntas iniciales",
    ),
    "commands": (
        "«/{}»",
        "el comando {}",
        "un comando sin nombre",
        "los comandos {}",
        "{} comandos",
    ),
}

_GONE: Final = "Ese paso o esa opción ya no está en tu menú. No cambiamos nada: elige de nuevo."
REFUSED: Final[dict[Refusal, str]] = {
    Refusal.STEP_GONE: _GONE,
    Refusal.EXIT_GONE: _GONE,
    Refusal.TARGET_GONE: _GONE,
    Refusal.EXIT_REPEATED: (
        "No sabemos cuál de las opciones cambiar. Toca «Editar» y elige en «Lleva a»."
    ),
    Refusal.EXIT_NEEDED: "Esta opción siempre lleva a un paso. Elige a cuál.",
    Refusal.KIND_UNKNOWN: "No pudimos agregar el paso. Elige otro tipo de paso.",
    Refusal.LAST_STEP: (
        "Tu menú necesita al menos un paso. Para quitar este, primero agrega otro."
    ),
    Refusal.REF_REPEATED: "Dos pasos nuevos se confunden entre sí. Agrégalos de a uno.",
    Refusal.TEXT_EMPTY: "Falta el texto del paso o de la opción. Escribe qué debe decir.",
    Refusal.TEXT_TOO_LONG: (
        "Un texto quedó más largo de lo que permite WhatsApp. Usa uno más corto."
    ),
    Refusal.TOTAL_NEEDED: "El resumen del pedido debe mostrar el total. Deja {total} en el texto.",
    Refusal.NO_OPTIONS: (
        "Ese paso no tiene opciones que se puedan agregar o quitar."
        " Elige uno con botones o con lista."
    ),
    Refusal.OPTIONS_FULL: "En ese paso no cabe otra opción. Quita una antes de agregar otra.",
    Refusal.LAST_OPTION: "Ese paso necesita al menos una opción. Agrega otra antes de quitar esta.",
    Refusal.LABEL_REPEATED: "Ese paso ya tiene una opción con ese nombre. Usa uno distinto.",
}

#: The three buttons of the order summary: `RouteExit.key` → the field with the destination.
_ORDER_FIELDS: Final = {
    ORDER_CONFIRM_ID: "confirm_next",
    ORDER_ADD_MORE_ID: "add_more_next",
    ORDER_CANCEL_ID: "cancel_next",
}
_ORDER_LABELS: Final = {
    "confirm_next": "confirm_label",
    "add_more_next": "add_more_label",
    "cancel_next": "cancel_label",
}
#: The fields of a step that hold a destination.
EXIT_FIELDS: Final = frozenset({"next", "next_after_pick", *_ORDER_FIELDS.values()})


def exit_id(kind: str, key: str) -> str:
    """The id the action knows an exit by, from its `RouteExit.key`."""
    return _ORDER_FIELDS.get(key, key) if kind == KIND_ORDER_SUMMARY else key


def edit_form(
    form: MenuForm, action: Action, *, taken: Collection[str] = ()
) -> tuple[MenuForm, Refusal | None]:
    """`form` after the action, or `form` itself when it changes nothing or cannot be done. A new
    step is the last one; `taken`, as in `apply_actions`.

    Whether it changes is seen in the form, not in the draft, where a destination never chosen
    and «Termina aquí» are the same."""
    edited = apply_actions(form_to_payload(form), [action], taken=taken)
    if edited.refusal is not None:
        return form, edited.refusal
    if isinstance(action, SetStart):
        changed = replace(form, start_node=edited.draft["start_node"])
    elif isinstance(action, RemoveStep):
        index = _index(form, action.step_id)
        changed = replace(form, nodes=[*form.nodes[:index], *form.nodes[index + 1 :]])
    elif isinstance(action, AddStep):
        [step_id] = edited.added
        changed = form
        if action.after is not None:
            changed = _brought(changed, edited.draft, *action.after)
        added = _added(step_id, edited.draft["nodes"][step_id])
        changed = replace(changed, nodes=[*changed.nodes, added])
    else:
        changed = _brought(form, edited.draft, action.step_id, action.exit_id)
    return (form if changed == form else changed), None


def _index(form: MenuForm, step_id: str) -> int:
    """An id used twice is the first one, as when saved."""
    return [n.node_id.strip() for n in form.nodes].index(step_id)


def _brought(form: MenuForm, draft: dict[str, Any], step_id: str, exit_: str) -> MenuForm:
    """`form` with the destination that `draft` has for that exit."""
    index = _index(form, step_id)
    leads = {e: at[key] for e, at, key in exit_slots(draft["nodes"][step_id])}
    nodes = list(form.nodes)
    nodes[index] = _leading(nodes[index], exit_, leads[exit_] or NONE_VALUE)
    return replace(form, nodes=nodes)


def _added(step_id: str, step: dict[str, Any]) -> NodeForm:
    """A new step as «Agregar paso» makes it in the list, with the destinations of `step`."""
    node = new_node(step["kind"], step_id, step["title"] or "")
    for exit_, holder, key in exit_slots(step):
        if node.kind in (KIND_BUTTONS, KIND_LIST):
            option = replace(new_option(node, "", holder[key]), option_id=exit_)
            node = replace(node, options=[*node.options, option])
        else:
            node = replace(node, **{exit_: holder[key] or ""})
    return node


def _leading(node: NodeForm, exit_: str, to: str) -> NodeForm:
    if node.kind not in (KIND_BUTTONS, KIND_LIST):
        return replace(node, **{exit_: to})
    options = [replace(o, next=to) if o.option_id.strip() == exit_ else o for o in node.options]
    return replace(node, options=options)


def _exit(node: NodeForm, exit_: str) -> tuple[str, str]:
    """(name, destination) of one exit."""
    if node.kind in (KIND_BUTTONS, KIND_LIST):
        option = next(o for o in node.options if o.option_id.strip() == exit_)
        return option.label.strip() or UNNAMED_EXIT, option.next
    if node.kind == KIND_ORDER_SUMMARY:
        return getattr(node, _ORDER_LABELS[exit_]).strip() or UNNAMED_EXIT, getattr(node, exit_)
    name = EXIT_PRODUCT_PICKED if node.kind == KIND_PRODUCTS else EXIT_AFTER
    return name, getattr(node, exit_)


def near_step(form: MenuForm, step_id: str) -> str:
    """The step to go on from once this one is removed: one that led to it, the start or the
    first of the others."""
    others = [n.node_id.strip() for n in form.nodes if n.node_id.strip() not in ("", step_id)]
    lost = pointing_at(form_to_payload(form), step_id)
    wanted = [*(step for step, _exit in lost.exits), form.start_node.strip(), *others]
    return next((i for i in wanted if i in others), "")


def edit_warned(form: MenuForm, action: AddStep) -> str:
    """What to say before adding a step that ends the conversation in the middle of it, or ""."""
    cut = cuts(form_to_payload(form), action)
    return CUTS.format(step=node_labels(form.nodes)[_index(form, cut)]) if cut else ""


def _removed(form: MenuForm, step_id: str, name: str) -> str:
    """Which options and ways in are left without a destination, by name the ways in."""
    said = REMOVED.format(step=name)
    if [n.node_id.strip() for n in form.nodes].count(step_id) > 1:
        return said  # the other one with that id takes its place
    lost = pointing_at(form_to_payload(form), step_id)
    if n := len(lost.exits):
        said += LOST_ONE if n == 1 else LOST_MANY.format(n=n)
    names = {way: getattr(lost, way) for way in _WAYS}
    n = sum(map(len, names.values()))
    ways = [_ways(way, its, n <= _LOST_SHOWN) for way, its in names.items() if its]
    if lost.start:
        ways.insert(0, LOST_START)
    if ways:
        sentence = LOST_ENTRIES if n + lost.start > 1 else LOST_ENTRY
        rest = sentence.format(also="También " if lost.exits else "", names=_listed(ways))
        said += rest if lost.exits else " " + rest[1].upper() + rest[2:]
    return said + (LOST_FALLBACK if lost.fallback else "")


def _ways(way: str, names: Sequence[str], by_name: bool) -> str:
    """The ways in of one type, by name or how many."""
    quote, one, unnamed, several, count = _WAYS[way]
    if len(names) == 1 and not names[0].strip():
        return unnamed
    said = [quote.format(excerpt(name.strip(), _LOST_CHARS)) for name in names if name.strip()]
    if len(names) == 1:
        return one.format(said[0])
    return (
        several.format(_listed(said))
        if by_name and len(said) == len(names)
        else count.format(len(names))
    )


def _listed(items: Sequence[str]) -> str:
    """«a, b y c», with a comma before the last «y» when one of the others has its own."""
    *others, last = items
    comma = "," if any(" y «" in item for item in others) else ""
    return f"{', '.join(others)}{comma} y {last}" if others else last


def edit_said(form: MenuForm, action: Action) -> str:
    """What `action`, which can be done, changes in `form`, the draft before it."""
    if isinstance(action, AddStep):
        return NOW_COMPLETE_FINAL if action.kind in FINAL else NOW_COMPLETE
    names: dict[str, str] = {}
    steps: dict[str, NodeForm] = {}
    for node, name in zip(form.nodes, node_labels(form.nodes), strict=True):
        if step_id := node.node_id.strip():
            names.setdefault(step_id, name)
            steps.setdefault(step_id, node)
    here = names[action.step_id]
    if isinstance(action, RemoveStep):
        return _removed(form, action.step_id, here)
    if isinstance(action, SetStart):
        old, before = form.start_node.strip(), BEFORE_STARTED
        if old == action.step_id:
            return ALREADY_STARTS.format(step=here)
        now = NOW_STARTS.format(step=here)
    else:
        label, old = _exit(steps[action.step_id], action.exit_id)
        old, before = old.strip(), BEFORE_LED
        if isinstance(action, Disconnect):
            if old in ("", NONE_VALUE):
                return ALREADY_ENDS.format(step=here)
            now = NOW_ENDS.format(step=here)
        elif old == action.to:
            return ALREADY_LEADS.format(exit=label, step=names[old])
        else:
            now = NOW_LEADS.format(exit=label, step=names[action.to])
    return now + (before.format(step=names[old]) if old in names else "")


__all__ = [
    "EXIT_FIELDS",
    "REFUSED",
    "Action",
    "AddStep",
    "Connect",
    "Disconnect",
    "Refusal",
    "RemoveStep",
    "SetStart",
    "edit_form",
    "edit_said",
    "edit_warned",
    "near_step",
    "exit_id",
]
