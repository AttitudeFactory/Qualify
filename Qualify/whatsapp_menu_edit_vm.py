"""The bridge between the editor's draft and `qualify_api.whatsapp.menus.edit` (m-25434835), and
what the screen says of each change. Pure.

The action works on the definition JSON; the form also holds what the JSON leaves out (the fields
of the other kinds, rows without a word, spaces). So only the destinations the action changed come
back, by step and exit id: nothing the owner typed takes the trip."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Final

from qualify_api.whatsapp.menus.edit import (
    Action,
    Connect,
    Disconnect,
    Refusal,
    SetStart,
    apply_actions,
    exit_slots,
)
from qualify_api.whatsapp.menus.schema import (
    ORDER_ADD_MORE_ID,
    ORDER_CANCEL_ID,
    ORDER_CONFIRM_ID,
)

from .whatsapp_menu_route import EXIT_AFTER, EXIT_PRODUCT_PICKED
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    NONE_VALUE,
    MenuForm,
    NodeForm,
    form_to_payload,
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

_GONE: Final = "Ese paso o esa opción ya no está en tu menú. No cambiamos nada: elige de nuevo."
REFUSED: Final[dict[Refusal, str]] = {
    Refusal.STEP_GONE: _GONE,
    Refusal.EXIT_GONE: _GONE,
    Refusal.TARGET_GONE: _GONE,
    Refusal.EXIT_REPEATED: (
        "No sabemos cuál de las opciones cambiar. Toca «Editar» y elige en «Lleva a»."
    ),
    Refusal.EXIT_NEEDED: "Esta opción siempre lleva a un paso. Elige a cuál.",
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


def edit_form(form: MenuForm, action: Action) -> tuple[MenuForm, Refusal | None]:
    """`form` after the action, or `form` itself when it changes nothing or cannot be done."""
    draft = form_to_payload(form)
    edited = apply_actions(draft, [action])
    if edited.refusal is not None or edited.draft == draft:
        return form, edited.refusal
    nodes: list[NodeForm] = []
    seen: set[str] = set()
    for node in form.nodes:
        node_id = node.node_id.strip()
        if node_id and node_id not in seen:  # an id used twice is the first one, as when saved
            seen.add(node_id)
            node = _with_exits(node, draft["nodes"][node_id], edited.draft["nodes"][node_id])
        nodes.append(node)
    return replace(form, start_node=edited.draft["start_node"], nodes=nodes), None


def _with_exits(node: NodeForm, before: dict[str, Any], after: dict[str, Any]) -> NodeForm:
    changed = {
        exit_: new[key] or NONE_VALUE
        for (exit_, old, key), (_, new, _) in zip(exit_slots(before), exit_slots(after))
        if old[key] != new[key]
    }
    if not changed:
        return node
    if node.kind not in (KIND_BUTTONS, KIND_LIST):
        return replace(node, **changed)
    options = [
        replace(o, next=changed[o.option_id.strip()]) if o.option_id.strip() in changed else o
        for o in node.options
    ]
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


def edit_said(form: MenuForm, action: Action) -> str:
    """What `action`, which can be done, changes in `form`, the draft before it."""
    names: dict[str, str] = {}
    steps: dict[str, NodeForm] = {}
    for node, name in zip(form.nodes, node_labels(form.nodes), strict=True):
        if step_id := node.node_id.strip():
            names.setdefault(step_id, name)
            steps.setdefault(step_id, node)
    here = names[action.step_id]
    if isinstance(action, SetStart):
        old, before = form.start_node, BEFORE_STARTED
        if old == action.step_id:
            return ALREADY_STARTS.format(step=here)
        now = NOW_STARTS.format(step=here)
    else:
        label, old = _exit(steps[action.step_id], action.exit_id)
        before = BEFORE_LED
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
    "Connect",
    "Disconnect",
    "Refusal",
    "SetStart",
    "edit_form",
    "edit_said",
    "exit_id",
]
