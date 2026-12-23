"""An existing menu, taking orders through the WhatsApp Flow form (m-25396782).

`find_doors(definition)` says where a customer enters the order list today;
`upgrade(definition, mode, doors)` points the chosen doors at the form («replace») or at a
question that offers the form and the list («both»). The summary's «Agregar más» moves to
the order list when it only got there through a replaced door: with an order open the form
shows the summary again, so it would go round in circles. It only moves arrows: option ids,
labels and counts stay, so no Meta limit can break, and the steps left behind are kept
(a tap on an old message still works, `engine._stale_reply`).

Pure: nothing is saved or published, the input is never mutated, and the same input gives
the same output (the new ids are not random, so a preview and the saved version agree).
A menu that already reaches the form only gets its payment answer turned on, so applying
the upgrade twice equals once: «nothing to change» is `result == definition`.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, get_args

from qualify_api.whatsapp.menus.ids import new_node_id, new_option_id
from qualify_api.whatsapp.menus.schema import (
    ButtonsNode,
    CollectNode,
    FlowNode,
    ListNode,
    MenuDefinition,
    Node,
    OrderSummaryNode,
    ProductsNode,
    TextNode,
)
from qualify_api.whatsapp.menus.starter import (
    PAYMENT_ANSWER_NODE_ID,
    gives_payment_data,
    is_payment_answer,
    reachable_nodes,
)

UpgradeMode = Literal["replace", "both"]
DoorKind = Literal["answer", "next", "start", "keyword", "command", "ice_breaker", "add_more"]
PaymentDataResult = Literal["turned_on", "already_on", "not_found"]

_SHORTCUTS: Final = frozenset({"keyword", "command", "ice_breaker"})

FORM_TITLE: Final = "Formulario de pedido"
FORM_BODY: Final = (
    "Pide tu producto en este formulario. Si quieres más, envíalo primero y luego escríbenos "
    "el resto por aquí. Una persona del equipo te confirma el pedido."
)
FORM_CTA: Final = "Hacer pedido"
CHOICE_TITLE: Final = "Cómo pedir"
CHOICE_BODY: Final = (
    "¿Cómo quieres hacer tu pedido? En el formulario pides un producto. Si quieres varios, "
    "elígelos de la lista."
)
CHOICE_FORM_LABEL: Final = "Llenar formulario"
CHOICE_LIST_LABEL: Final = "Elegir de la lista"


@dataclass(frozen=True)
class Door:
    """One arrow into the order list: a button or list row (`answer`), the «después» of a
    text or a question (`next`), the start step, or a shortcut. `add_more` is the summary's
    «Agregar más»: only ever in `UpgradeChanges`, never one to choose."""

    kind: DoorKind
    target: str  # the step it leads to today
    step: str | None = None  # the step it is in (`answer`, `next`, `add_more`)
    step_title: str | None = None
    #: The option id, the keyword, the command name or the ice breaker's text.
    key: str = ""
    #: What the customer taps or types; empty for `next` and `start`.
    label: str = ""


@dataclass(frozen=True)
class DoorSearch:
    #: The menu already reaches the form: there is nothing to choose (`doors` is empty).
    uses_form: bool = False
    #: The order lists: a products step that leads to the order summary.
    order_lists: tuple[str, ...] = ()
    #: What the owner may choose from. Without an order list, every answer of the menu.
    doors: tuple[Door, ...] = ()
    #: The doors to use without asking; empty when the owner has to choose.
    recognised: tuple[Door, ...] = ()


@dataclass(frozen=True)
class DoorChange:
    door: Door
    before: str  # step ids: `before` in the old definition, `after` in the new one
    after: str


@dataclass(frozen=True)
class UpgradeChanges:
    doors: tuple[DoorChange, ...]
    payment_data: PaymentDataResult


def _walk(
    definition: MenuDefinition, starts: Iterable[str], stops: Collection[str] = ()
) -> set[str]:
    """The steps reached from `starts`, not entering `stops`."""
    seen: set[str] = set()
    queue = list(starts)
    while queue:
        node_id = queue.pop()
        if node_id not in seen and node_id not in stops:
            seen.add(node_id)
            queue.extend(definition.nodes[node_id].references())
    return seen


def _step_doors(node_id: str, node: Node) -> list[Door]:
    if isinstance(node, TextNode | CollectNode):
        return [Door("next", node.next, node_id, node.title)] if node.next else []
    if isinstance(node, ButtonsNode):
        return [Door("answer", o.next, node_id, node.title, o.id, o.label) for o in node.options]
    if isinstance(node, ListNode):
        return [
            Door("answer", r.next, node_id, node.title, r.id, r.title)
            for s in node.sections
            for r in s.rows
        ]
    return []


def _entry_doors(definition: MenuDefinition) -> list[Door]:
    entry = definition.entry
    return [
        Door("start", definition.start_node),
        *(Door("keyword", n, key=w, label=w) for w, n in sorted(entry.keywords.items())),
        *(Door("command", c.node, key=c.name, label=c.name) for c in entry.commands),
        *(Door("ice_breaker", i.node, key=i.text, label=i.text) for i in entry.ice_breakers),
    ]


def find_doors(definition: MenuDefinition) -> DoorSearch:
    """Where customers start an order. Arrows out of the order itself (list, «Producto
    agregado», summary) are not doors."""
    reachable = reachable_nodes(definition)
    if any(isinstance(definition.nodes[i], FlowNode) for i in reachable):
        return DoorSearch(uses_form=True)
    summaries = {i for i in reachable if isinstance(definition.nodes[i], OrderSummaryNode)}
    lists = tuple(
        i
        for i in reachable
        if isinstance(definition.nodes[i], ProductsNode) and summaries & _walk(definition, [i])
    )
    if not lists:
        answers = [d for i in reachable for d in _step_doors(i, definition.nodes[i])]
        return DoorSearch(doors=tuple(d for d in answers if d.kind == "answer"))

    order = {*lists, *summaries}
    entries = _entry_doors(definition)
    outside = _walk(definition, [d.target for d in entries], order)
    inside_steps = [
        d for i in reachable if i in outside for d in _step_doors(i, definition.nodes[i])
    ]
    doors = tuple(d for d in [*inside_steps, *entries] if d.target in order)
    # One answer into one list, and nothing else but shortcuts to that same list.
    one_way = (
        sum(d.kind not in _SHORTCUTS for d in doors) == 1
        and all(d.kind != "start" for d in doors)
        and len({d.target for d in doors}) == 1
        and doors[0].target in lists
    )
    return DoorSearch(order_lists=lists, doors=doors, recognised=doors if one_way else ())


def _with_shortcuts(found: DoorSearch, chosen: Collection[Door]) -> list[Door]:
    """`chosen` plus the shortcuts into an order step no other answer leads to any more."""
    follow = {d.target for d in chosen if d.kind not in _SHORTCUTS} if found.order_lists else set()
    follow -= {d.target for d in found.doors if d.kind not in _SHORTCUTS and d not in chosen}
    return [d for d in found.doors if d in chosen or (d.kind in _SHORTCUTS and d.target in follow)]


def _retarget(data: dict[str, Any], door: Door, target: str) -> None:
    entry = data["entry"]
    if door.kind == "start":
        data["start_node"] = target
    elif door.kind == "keyword":
        entry["keywords"][door.key] = target
    elif door.kind == "command":
        next(c for c in entry["commands"] if c["name"] == door.key)["node"] = target
    elif door.kind == "ice_breaker":
        next(i for i in entry["ice_breakers"] if i["text"] == door.key)["node"] = target
    else:
        node = data["nodes"][door.step]
        if door.kind == "next":
            node["next"] = target
        else:
            options = node.get("options") or [r for s in node["sections"] for r in s["rows"]]
            next(o for o in options if o["id"] == door.key)["next"] = target


def _keep_adding(
    before: MenuDefinition, data: dict[str, Any], order_lists: Sequence[str]
) -> DoorChange | None:
    """Points «Agregar más» at the list it reached before, when the upgrade cut the way."""
    after = MenuDefinition.model_validate(data)
    for node_id, node in before.nodes.items():
        if not isinstance(node, OrderSummaryNode):
            continue
        old = node.add_more_next
        reached = _walk(before, [old], {node_id})
        lists = [i for i in order_lists if i in reached]
        if lists and not _walk(after, [old], {node_id}) & set(order_lists):
            data["nodes"][node_id]["add_more_next"] = lists[0]
            door = Door("add_more", old, node_id, node.title, label=node.add_more_label)
            return DoorChange(door, old, lists[0])
    return None


def _one() -> str:
    return "1"  # a fixed suffix keeps the upgrade pure; `ids` still widens it if taken


def _add_choice(data: dict[str, Any], *, form: str, order_list: str) -> str:
    nodes = data["nodes"]
    taken = {
        o["id"]
        for n in nodes.values()
        for o in [*n.get("options", []), *(r for s in n.get("sections", []) for r in s["rows"])]
    }
    node_id = new_node_id(CHOICE_TITLE, nodes, token=_one)
    nodes[node_id] = {
        "kind": "buttons",
        "title": CHOICE_TITLE,
        "body": CHOICE_BODY,
        "options": [
            {"id": new_option_id(label, taken, token=_one), "label": label, "next": target}
            for label, target in ((CHOICE_FORM_LABEL, form), (CHOICE_LIST_LABEL, order_list))
        ],
    }
    return node_id


def upgrade(
    definition: MenuDefinition, mode: UpgradeMode, doors: Sequence[Door]
) -> tuple[MenuDefinition, UpgradeChanges]:
    """The menu with `doors` (from `find_doors` on this same definition) leading to the
    form, and what changed. Shortcuts follow the answers they shared the list with. Raises
    `ValueError` for no door, a door that is not one of the found ones, or `both` on a menu
    with no order list to offer. On a menu that already uses the form `doors` is not read."""
    if mode not in get_args(UpgradeMode):
        raise ValueError(f"unknown mode {mode!r}")
    found = find_doors(definition)
    data = definition.model_dump(mode="json")
    changes: list[DoorChange] = []
    if not found.uses_form:
        unknown = [d for d in doors if d not in found.doors]
        if unknown or not doors:
            raise ValueError(f"not a door of this menu: {unknown}" if unknown else "no door chosen")
        if mode == "both" and not found.order_lists:
            raise ValueError("this menu has no order list to offer next to the form")
        nodes = data["nodes"]
        form = next((i for i, n in nodes.items() if n["kind"] == "flow"), None)
        if form is None:
            form = new_node_id(FORM_TITLE, nodes, token=_one)
            nodes[form] = {
                "kind": "flow",
                "title": FORM_TITLE,
                "body": FORM_BODY,
                "cta": FORM_CTA,
            }
        choices: dict[str, str] = {}  # order list → its question
        for door in _with_shortcuts(found, doors):
            after = form
            if mode == "both":
                # A door straight to the summary offers the (first) list instead.
                shown = door.target if door.target in found.order_lists else found.order_lists[0]
                if shown not in choices:
                    choices[shown] = _add_choice(data, form=form, order_list=shown)
                after = choices[shown]
            _retarget(data, door, after)
            changes.append(DoorChange(door, door.target, after))
        if add_more := _keep_adding(definition, data, found.order_lists):
            changes.append(add_more)

    payment: PaymentDataResult = "not_found"
    if gives_payment_data(definition):
        payment = "already_on"
    elif is_payment_answer(PAYMENT_ANSWER_NODE_ID, definition.nodes.get(PAYMENT_ANSWER_NODE_ID)):
        data["nodes"][PAYMENT_ANSWER_NODE_ID]["offers_payment_data"] = True
        payment = "turned_on"
    return MenuDefinition.model_validate(data), UpgradeChanges(tuple(changes), payment)


__all__ = [
    "Door",
    "DoorChange",
    "DoorSearch",
    "UpgradeChanges",
    "UpgradeMode",
    "find_doors",
    "upgrade",
]
