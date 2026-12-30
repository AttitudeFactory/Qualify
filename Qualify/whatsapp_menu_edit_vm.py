"""The bridge between the editor's draft and `qualify_api.whatsapp.menus.edit` (m-25434835), and
what the screen says of each change. Pure.

The action works on the definition JSON; the form also holds what the JSON leaves out (the fields
of the other kinds, rows without a word, spaces). So only the destination the action names comes
back: nothing the owner typed takes the trip."""

from __future__ import annotations

from dataclasses import replace
from typing import Final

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
    """`form` after the action, or `form` itself when it changes nothing or cannot be done.

    Whether it changes is seen in the form, not in the draft, where a destination never chosen
    and «Termina aquí» are the same."""
    edited = apply_actions(form_to_payload(form), [action])
    if edited.refusal is not None:
        return form, edited.refusal
    if isinstance(action, SetStart):
        changed = replace(form, start_node=edited.draft["start_node"])
    else:
        # An id used twice is the first one, as when saved.
        index = [n.node_id.strip() for n in form.nodes].index(action.step_id)
        leads = {e: at[key] for e, at, key in exit_slots(edited.draft["nodes"][action.step_id])}
        nodes = list(form.nodes)
        nodes[index] = _leading(nodes[index], action.exit_id, leads[action.exit_id] or NONE_VALUE)
        changed = replace(form, nodes=nodes)
    return (form if changed == form else changed), None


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
    "Connect",
    "Disconnect",
    "Refusal",
    "SetStart",
    "edit_form",
    "edit_said",
    "exit_id",
]
