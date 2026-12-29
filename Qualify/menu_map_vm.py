"""What the menu map draws (m-25434828): its switch and the data sent to the browser.

Exits, returns and loose steps come from `menu_route`; nothing here computes a route.
"""

from __future__ import annotations

import os
from typing import Any, Final

from .menu_map_layout import DEFAULT_SIZE, Direction, StepSize, layout
from .whatsapp_menu_route import RETURN_TO, menu_route
from .whatsapp_menu_vm import KIND_LABELS, MenuForm, NodeForm, node_labels

#: `off` (default), `view` or `edit`; anything else is `off`.
MENU_MAP_SWITCH: Final = "QUALIFY_MENU_MAP"
LEADS_TO: Final = "Lleva a {step}"


def menu_map_mode() -> str:
    """Read on every call: the server decides at run time, never the export."""
    value = os.environ.get(MENU_MAP_SWITCH, "").strip().lower()
    return value if value in ("view", "edit") else "off"


def menu_map(
    form: MenuForm, direction: Direction = "LR", size: StepSize = DEFAULT_SIZE
) -> dict[str, list[dict[str, Any]]] | None:
    """`{"nodes": …, "edges": …}` of the draft, even a broken one; `None` with the switch off.

    A return is not an edge (it would be a long line): its step lists it under `returns`.
    So is an exit from a loose step to one that is not: loose steps are drawn last.
    A missing target draws nothing, and a repeated or empty step id counts as in `menu_route`.
    """
    if menu_map_mode() == "off":
        return None
    route = menu_route(form)
    steps: dict[str, tuple[NodeForm, str]] = {}
    for node, name in zip(form.nodes, node_labels(form.nodes)):
        steps.setdefault(node.node_id.strip(), (node, name))

    # Conversation order: depth first from the entries, options in their order.
    order: dict[str, None] = {}
    pending = [*(e.target for e in route.entries if e.target), *route.steps][::-1]
    while pending:
        step_id = pending.pop()
        if step_id not in order:
            order[step_id] = None
            exits = route.steps[step_id].exits
            pending += [e.target for e in exits if e.target and not e.is_return][::-1]

    edges: list[dict[str, str]] = []
    returns: dict[str, list[dict[str, str]]] = {}
    seen: set[str] = set()
    for step_id in order:
        for exit_ in route.steps[step_id].exits:
            if exit_.target is None:
                continue
            line_id = base = f"{step_id}:{exit_.key}"
            n = 1
            while line_id in seen:  # a broken draft can repeat an option id
                n += 1
                line_id = f"{base}#{n}"
            seen.add(line_id)
            back = route.steps[step_id].is_loose and not route.steps[exit_.target].is_loose
            if exit_.is_return or back:
                text = RETURN_TO if exit_.is_return else LEADS_TO
                label = text.format(step=steps[exit_.target][1])
                returns.setdefault(step_id, []).append({"id": line_id, "label": label})
            else:
                edges.append({"id": line_id, "source": step_id, "target": exit_.target})

    positions = layout(
        list(order),
        [(e["source"], e["target"]) for e in edges],
        {i for i, step in route.steps.items() if step.is_loose},
        direction,
        size,
    )
    nodes: list[dict[str, Any]] = []
    for step_id in order:
        node, name = steps[step_id]
        x, y = positions[step_id]
        data: dict[str, Any] = {
            "id": step_id,
            "x": x,
            "y": y,
            "title": name,
            "kind": node.kind,
            "kindLabel": KIND_LABELS[node.kind],
        }
        if step_id in returns:
            data["returns"] = returns[step_id]
        nodes.append(data)
    return {"nodes": nodes, "edges": edges}
