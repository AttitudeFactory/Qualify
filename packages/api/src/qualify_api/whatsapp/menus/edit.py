"""Changes to a menu draft, by step and exit id (m-25434835). Pure: no database, no screen.

The draft is the definition JSON, **not validated**: a menu being edited has empty destinations
and half-written steps, and a change must not wait for the rest to be right. A `null` is as
nothing there. Whoever saves or publishes validates it, as always.

`apply_actions` runs a list of actions in order and all or nothing: with one that cannot be done
the draft comes back as it was, with the reason. The reasons are codes; the words belong to the
screen. The input is never changed.

An exit is named by its step and its own id, never by its position: the id of the button or of
the list row, or the name of the field that holds the destination (`next`, `next_after_pick`,
`confirm_next`, `add_more_next`, `cancel_next`).
"""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

#: The menu definition as JSON, whole or half written.
Draft = dict[str, Any]


@dataclass(frozen=True)
class Connect:
    """`exit_id` of `step_id` leads to `to`, and nowhere else."""

    step_id: str
    exit_id: str
    to: str


@dataclass(frozen=True)
class Disconnect:
    """The conversation ends in `step_id`. Only a text may: its `next` is optional."""

    step_id: str
    exit_id: str


@dataclass(frozen=True)
class SetStart:
    step_id: str


Action = Connect | Disconnect | SetStart


class Refusal(StrEnum):
    STEP_GONE = "step_gone"
    EXIT_GONE = "exit_gone"
    EXIT_REPEATED = "exit_repeated"  # two options with that id: which one is not known
    TARGET_GONE = "target_gone"
    EXIT_NEEDED = "exit_needed"  # only the exit of a text can be left without a destination


@dataclass(frozen=True)
class Edited:
    draft: Draft
    refusal: Refusal | None = None
    refused_at: int = -1  # which action of the list

    @property
    def ok(self) -> bool:
        return self.refusal is None


#: The kinds whose destinations are fields of the step. A step for a person and the order form
#: have no exit.
_FIELDS: dict[str, tuple[str, ...]] = {
    "text": ("next",),
    "collect": ("next",),
    "products": ("next_after_pick",),
    "order_summary": ("confirm_next", "add_more_next", "cancel_next"),
}


def exit_slots(step: Draft) -> list[tuple[str, Draft, str]]:
    """(exit id, the object that holds its destination, the key in it), in order."""
    kind = step.get("kind", "")
    if kind == "buttons":
        options = step.get("options") or []
    elif kind == "list":
        sections = step.get("sections") or []
        options = [row for section in sections if section for row in section.get("rows") or []]
    else:
        return [(field, step, field) for field in _FIELDS.get(kind, ())]
    return [(option.get("id") or "", option, "next") for option in options if option]


def apply_actions(draft: Draft, actions: Sequence[Action]) -> Edited:
    changed = deepcopy(draft)
    for at, action in enumerate(actions):
        refusal = _apply(changed, action)
        if refusal is not None:
            return Edited(draft, refusal, at)
    return Edited(changed)


def _apply(draft: Draft, action: Action) -> Refusal | None:
    steps = draft.get("nodes") or {}
    step = steps.get(action.step_id)
    if step is None:
        return Refusal.STEP_GONE
    if isinstance(action, SetStart):
        draft["start_node"] = action.step_id
        return None
    found = [slot for slot in exit_slots(step) if slot[0] and slot[0] == action.exit_id]
    if not found:
        return Refusal.EXIT_GONE
    if len(found) > 1:
        return Refusal.EXIT_REPEATED
    [(_exit_id, holder, key)] = found
    if isinstance(action, Disconnect):
        if step["kind"] != "text":
            return Refusal.EXIT_NEEDED
        holder[key] = None
        return None
    if steps.get(action.to) is None:
        return Refusal.TARGET_GONE
    holder[key] = action.to
    return None


__all__ = [
    "Action",
    "Connect",
    "Disconnect",
    "Draft",
    "Edited",
    "Refusal",
    "SetStart",
    "apply_actions",
    "exit_slots",
]
