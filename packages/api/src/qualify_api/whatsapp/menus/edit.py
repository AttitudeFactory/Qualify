"""Changes to a menu draft, by step and exit id (m-25434835, m-25434836). Pure: no database, no
screen.

The draft is the definition JSON, **not validated**: a menu being edited has empty destinations
and half-written steps, and a change must not wait for the rest to be right. A `null` is as
nothing there. Whoever saves or publishes validates it, as always.

`apply_actions` runs a list of actions in order and all or nothing: with one that cannot be done
the draft comes back as it was, with the reason. The reasons are codes; the words belong to the
screen. The input is never changed.

An exit is named by its step and its own id, never by its position: the id of the button or of
the list row, or the name of the field that holds the destination (`next`, `next_after_pick`,
`confirm_next`, `add_more_next`, `cancel_next`).

A step that is added gets its id here (`ids.py`); `Edited.added` says which one. Of a step that is
removed, whatever led to it still names it: a destination that is gone, which the validation asks
for. Emptied, the «Después» of a text would end the conversation without anybody deciding it.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .ids import new_node_id, new_option_id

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


@dataclass(frozen=True)
class AddStep:
    """A new step called `title`. `after`, (step id, exit id): that exit leads to it, and it goes
    on to where the exit led, by its first exit. One that ends the conversation (`FINAL`) does
    not: ask before, `cuts` says which step loses that way in."""

    kind: str
    title: str = ""
    after: tuple[str, str] | None = None


@dataclass(frozen=True)
class RemoveStep:
    step_id: str


Action = Connect | Disconnect | SetStart | AddStep | RemoveStep


class Refusal(StrEnum):
    STEP_GONE = "step_gone"
    EXIT_GONE = "exit_gone"
    EXIT_REPEATED = "exit_repeated"  # two options with that id: which one is not known
    TARGET_GONE = "target_gone"
    EXIT_NEEDED = "exit_needed"  # only the exit of a text can be left without a destination
    KIND_UNKNOWN = "kind_unknown"
    LAST_STEP = "last_step"  # a menu has one step at least


@dataclass(frozen=True)
class Edited:
    draft: Draft
    refusal: Refusal | None = None
    refused_at: int = -1  # which action of the list
    added: tuple[str, ...] = ()  # the ids of the new steps, in the order of their actions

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
#: The steps where the conversation ends for the menu: a person goes on, or the order arrives.
FINAL = frozenset({"handoff", "flow"})
KINDS = FINAL | _FIELDS.keys() | {"buttons", "list"}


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


@dataclass(frozen=True)
class Pointing:
    """Everything of a draft that leads to one step."""

    exits: tuple[tuple[str, str], ...] = ()  # (step id, exit id); not the step's own
    start: bool = False
    keywords: tuple[str, ...] = ()
    ice_breakers: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    fallback: bool = False


def pointing_at(draft: Draft, step_id: str) -> Pointing:
    """What is left without a destination when `step_id` is removed."""
    entry = draft.get("entry") or {}

    def rows(table: str, name: str) -> tuple[str, ...]:
        found = [row for row in entry.get(table) or [] if row and row.get("node") == step_id]
        return tuple(row.get(name) or "" for row in found)

    return Pointing(
        exits=tuple(
            (other, exit_id)
            for other, step in (draft.get("nodes") or {}).items()
            if step and other != step_id
            for exit_id, holder, key in exit_slots(step)
            if holder.get(key) == step_id
        ),
        start=draft.get("start_node") == step_id,
        keywords=tuple(w for w, to in (entry.get("keywords") or {}).items() if to == step_id),
        ice_breakers=rows("ice_breakers", "text"),
        commands=rows("commands", "name"),
        fallback=entry.get("fallback_node") == step_id,
    )


def cuts(draft: Draft, action: AddStep) -> str:
    """The step that may be left without a way in: the one `action.after` leads to, when the new
    one ends the conversation. "" when there is none."""
    if action.kind not in FINAL or action.after is None:
        return ""
    steps = draft.get("nodes") or {}
    step_id, exit_id = action.after
    slots = exit_slots(steps.get(step_id) or {})
    leads = next((holder.get(key) for e, holder, key in slots if e and e == exit_id), None)
    return leads if leads and steps.get(leads) is not None else ""


def apply_actions(
    draft: Draft, actions: Sequence[Action], *, taken: Collection[str] = ()
) -> Edited:
    """`taken`: ids a new step may not have besides those of the draft, such as those of older
    versions, whose messages are still in the chats."""
    changed = deepcopy(draft)
    added: list[str] = []
    for at, action in enumerate(actions):
        if isinstance(action, AddStep):
            refusal = _add(changed, action, taken, added)
        else:
            refusal = _apply(changed, action)
        if refusal is not None:
            return Edited(draft, refusal, at)
    return Edited(changed, added=tuple(added))


def _exit_of(steps: dict[str, Any], step_id: str, exit_id: str) -> tuple[Draft, str] | Refusal:
    """The object that holds the destination of that exit, and the key in it."""
    step = steps.get(step_id)
    if step is None:
        return Refusal.STEP_GONE
    found = [slot for slot in exit_slots(step) if slot[0] and slot[0] == exit_id]
    if len(found) != 1:
        return Refusal.EXIT_REPEATED if found else Refusal.EXIT_GONE
    return found[0][1:]


def _named(draft: Draft) -> Iterator[str]:
    """Every step id the draft names, also of steps that are gone."""
    entry = draft.get("entry") or {}
    for step_id, step in (draft.get("nodes") or {}).items():
        yield step_id
        yield from (holder.get(key) or "" for _, holder, key in exit_slots(step or {}))
    yield from (to or "" for to in (entry.get("keywords") or {}).values())
    for row in [*(entry.get("ice_breakers") or []), *(entry.get("commands") or [])]:
        yield (row or {}).get("node") or ""
    yield draft.get("start_node") or ""
    yield entry.get("fallback_node") or ""


def _add(draft: Draft, action: AddStep, taken: Collection[str], added: list[str]) -> Refusal | None:
    if action.kind not in KINDS:
        return Refusal.KIND_UNKNOWN
    if draft.get("nodes") is None:
        draft["nodes"] = {}
    steps = draft["nodes"]
    leads = ""
    way = None
    if action.after is not None:
        way = _exit_of(steps, *action.after)
        if isinstance(way, Refusal):
            return way
        leads = way[0].get(way[1]) or ""
    step: Draft = {"kind": action.kind, "title": action.title or None}
    step |= {field: None if action.kind == "text" else "" for field in _FIELDS.get(action.kind, ())}
    if steps.get(leads) is not None and action.kind not in FINAL:
        if action.kind in ("buttons", "list"):  # its first option, still without a name
            option = {"id": new_option_id("", ()), "next": ""}
            if action.kind == "buttons":
                step["options"] = [{**option, "label": ""}]
            else:
                step["sections"] = [{"title": "", "rows": [{**option, "title": ""}]}]
        _, holder, key = exit_slots(step)[0]
        holder[key] = leads
    step_id = new_node_id(action.title, {*_named(draft), *taken})
    steps[step_id] = step
    if way is not None:
        holder, key = way
        holder[key] = step_id
    added.append(step_id)
    return None


def _apply(draft: Draft, action: Connect | Disconnect | SetStart | RemoveStep) -> Refusal | None:
    steps = draft.get("nodes") or {}
    if steps.get(action.step_id) is None:
        return Refusal.STEP_GONE
    if isinstance(action, SetStart):
        draft["start_node"] = action.step_id
        return None
    if isinstance(action, RemoveStep):
        if sum(step is not None for step in steps.values()) <= 1:
            return Refusal.LAST_STEP
        del steps[action.step_id]
        return None
    way = _exit_of(steps, action.step_id, action.exit_id)
    if isinstance(way, Refusal):
        return way
    holder, key = way
    if isinstance(action, Disconnect):
        if steps[action.step_id]["kind"] != "text":
            return Refusal.EXIT_NEEDED
        holder[key] = None
        return None
    if steps.get(action.to) is None:
        return Refusal.TARGET_GONE
    holder[key] = action.to
    return None


__all__ = [
    "FINAL",
    "KINDS",
    "Action",
    "AddStep",
    "Connect",
    "Disconnect",
    "Draft",
    "Edited",
    "Pointing",
    "Refusal",
    "RemoveStep",
    "SetStart",
    "apply_actions",
    "cuts",
    "exit_slots",
    "pointing_at",
]
