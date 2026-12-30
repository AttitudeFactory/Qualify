"""Changes to a menu draft, by step and exit id (m-25434835, m-25434836, m-25434965). Pure: no
database, no screen.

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

Whoever writes a whole list at once does not know that id yet: `AddStep.ref` is a name for the new
step that only the later actions of the same list understand. `Edited.done` has them with the id.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from .ids import new_node_id, new_option_id
from .schema import (
    BODY_MAX_LEN,
    BUTTON_TITLE_MAX_LEN,
    LIST_ROW_TITLE_MAX_LEN,
    MAX_BUTTONS,
    MAX_LIST_ROWS,
    normalize_keyword,
)

#: The menu definition as JSON, whole or half written.
Draft = dict[str, Any]


@dataclass(frozen=True)
class AiSource:
    """Who wrote an AI change: the model and the version of its instructions."""

    model_id: str
    prompt_version: str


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
    not: ask before, `cuts` says which step loses that way in.

    With `text` the step is born written: what it says, and what its kind requires and nobody
    chooses (`_BORN`). `ref`: how later actions of the list name it; no step has that id."""

    kind: str
    title: str = ""
    after: tuple[str, str] | None = None
    text: str = ""
    ref: str = ""


@dataclass(frozen=True)
class RemoveStep:
    step_id: str


@dataclass(frozen=True)
class SetText:
    """What the step says to the customer: its body, its question or its message."""

    step_id: str
    text: str


@dataclass(frozen=True)
class SetWelcome:
    """The welcome sent before the first step, which is no step. Empty: there is none."""

    text: str


@dataclass(frozen=True)
class SetOptionLabel:
    """The words of a button, of a list row or of a button of the order summary."""

    step_id: str
    exit_id: str
    label: str


@dataclass(frozen=True)
class AddOption:
    """A button or a list row, the last one of its step, that leads to `to`. Its id is made here."""

    step_id: str
    label: str
    to: str


@dataclass(frozen=True)
class RemoveOption:
    step_id: str
    exit_id: str


Action = (
    Connect
    | Disconnect
    | SetStart
    | AddStep
    | RemoveStep
    | SetText
    | SetWelcome
    | SetOptionLabel
    | AddOption
    | RemoveOption
)


class Refusal(StrEnum):
    STEP_GONE = "step_gone"
    EXIT_GONE = "exit_gone"
    EXIT_REPEATED = "exit_repeated"  # two options with that id: which one is not known
    TARGET_GONE = "target_gone"
    EXIT_NEEDED = "exit_needed"  # only the exit of a text can be left without a destination
    KIND_UNKNOWN = "kind_unknown"
    LAST_STEP = "last_step"  # a menu has one step at least
    REF_REPEATED = "ref_repeated"  # that name is another new step's, or the id of a step
    TEXT_EMPTY = "text_empty"
    TEXT_TOO_LONG = "text_too_long"  # what WhatsApp takes, for a text or for a label
    TOTAL_NEEDED = "total_needed"  # the text of the order summary has to say {total}
    NO_OPTIONS = "no_options"  # the step has none, or its buttons are fixed
    OPTIONS_FULL = "options_full"
    LAST_OPTION = "last_option"  # a step with options has one at least
    LABEL_REPEATED = "label_repeated"  # another option of the step reads the same


@dataclass(frozen=True)
class Edited:
    draft: Draft
    refusal: Refusal | None = None
    refused_at: int = -1  # which action of the list
    added: tuple[str, ...] = ()  # the ids of the new steps, in the order of their actions
    done: tuple[Action, ...] = ()  # what was done, each `ref` already an id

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

#: Where each kind keeps what it says; the others in `body`.
_TEXT_FIELD = {"collect": "prompt", "handoff": "message"}
#: What else a written step needs to be valid, as the editor fills it in.
_BORN: dict[str, Draft] = {
    "list": {"button_label": "Ver opciones"},
    "handoff": {"reason": "customer_request"},
}
_SECTION = "Opciones"
#: The key of an option's words and how long they may be.
_LABEL = {"buttons": ("label", BUTTON_TITLE_MAX_LEN), "list": ("title", LIST_ROW_TITLE_MAX_LEN)}
_MAX_OPTIONS = {"buttons": MAX_BUTTONS, "list": MAX_LIST_ROWS}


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
    done: list[Action] = []
    refs: dict[str, str] = {}
    # A generated id is never one of the names of the list.
    taken = {*taken, *(a.ref for a in actions if isinstance(a, AddStep) and a.ref)}
    for at, named in enumerate(actions):
        action = _with_ids(named, refs)
        if isinstance(action, AddStep):
            if action.ref and (action.ref in refs or action.ref in _named(changed)):
                return Edited(draft, Refusal.REF_REPEATED, at)
            refusal = _add(changed, action, taken, added)
            if refusal is None and action.ref:
                refs[action.ref] = added[-1]
        else:
            refusal = _apply(changed, action)
        if refusal is not None:
            return Edited(draft, refusal, at)
        done.append(action)
    return Edited(changed, added=tuple(added), done=tuple(done))


def _with_ids(action: Action, refs: dict[str, str]) -> Action:
    """The action with the id of each new step in place of its name."""
    if isinstance(action, AddStep):
        if action.after is None:
            return action
        step_id, exit_id = action.after
        return replace(action, after=(refs.get(step_id, step_id), exit_id))
    names = {f: refs[v] for f in ("step_id", "to") if (v := getattr(action, f, "")) in refs}
    return replace(action, **names)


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
    if action.text:
        step |= _BORN.get(action.kind, {})
        if refusal := _write(step, action.text):
            return refusal
    step_id = new_node_id(action.title, {*_named(draft), *taken})
    steps[step_id] = step
    if way is not None:
        holder, key = way
        holder[key] = step_id
    added.append(step_id)
    return None


def _too_long(text: str, limit: int) -> Refusal | None:
    if not text.strip():
        return Refusal.TEXT_EMPTY
    return Refusal.TEXT_TOO_LONG if len(text.strip()) > limit else None


def _write(step: Draft, text: str) -> Refusal | None:
    kind = step.get("kind")
    if kind not in KINDS:
        return Refusal.KIND_UNKNOWN
    if refusal := _too_long(text, BODY_MAX_LEN):
        return refusal
    if kind == "order_summary" and "{total}" not in text:
        return Refusal.TOTAL_NEEDED
    step[_TEXT_FIELD.get(kind, "body")] = text.strip()
    return None


def _label_refused(step: Draft, label: str, but: Draft | None = None) -> Refusal | None:
    """Why an option of the step cannot be called `label`; `but` is the option itself."""
    key, limit = _LABEL[step["kind"]]
    others = [holder for _, holder, _ in exit_slots(step) if holder is not but]
    if refusal := _too_long(label, limit):
        return refusal
    same = normalize_keyword(label)
    repeated = any(normalize_keyword(o.get(key) or "") == same for o in others)
    return Refusal.LABEL_REPEATED if repeated else None


def _relabel(step: Draft, option: Draft, key: str, label: str) -> Refusal | None:
    if step["kind"] in _LABEL:
        refusal = _label_refused(step, label, option)
        option[_LABEL[step["kind"]][0]] = label.strip()
        return refusal
    if step["kind"] != "order_summary":
        return Refusal.NO_OPTIONS
    option[key.replace("_next", "_label")] = label.strip()
    return _too_long(label, BUTTON_TITLE_MAX_LEN)


def _add_option(steps: dict[str, Any], action: AddOption) -> Refusal | None:
    step = steps[action.step_id]
    kind = step.get("kind")
    if kind not in _LABEL:
        return Refusal.NO_OPTIONS
    if steps.get(action.to) is None:
        return Refusal.TARGET_GONE
    slots = exit_slots(step)
    if len(slots) >= _MAX_OPTIONS[kind]:
        return Refusal.OPTIONS_FULL
    if refusal := _label_refused(step, action.label):
        return refusal
    label = action.label.strip()
    option = {
        "id": new_option_id(label, {e for e, _, _ in slots}),
        _LABEL[kind][0]: label,
        "next": action.to,
    }
    if kind == "buttons":
        step["options"] = [*(step.get("options") or []), option]
        return None
    sections = [s for s in step.get("sections") or [] if s] or [{"title": _SECTION}]
    sections[-1]["rows"] = [*(sections[-1].get("rows") or []), option]
    step["sections"] = sections
    return None


def _remove_option(step: Draft, option: Draft) -> Refusal | None:
    if step["kind"] not in _LABEL:
        return Refusal.NO_OPTIONS
    if len(exit_slots(step)) <= 1:
        return Refusal.LAST_OPTION
    if step["kind"] == "buttons":
        step["options"] = [o for o in step["options"] if o is not option]
        return None
    for section in step["sections"]:
        if section and any(row is option for row in section.get("rows") or []):
            section["rows"] = [row for row in section["rows"] if row is not option]
            if not section["rows"]:
                step["sections"] = [s for s in step["sections"] if s is not section]
    return None


def _apply(
    draft: Draft,
    action: Connect
    | Disconnect
    | SetStart
    | RemoveStep
    | SetText
    | SetWelcome
    | SetOptionLabel
    | AddOption
    | RemoveOption,
) -> Refusal | None:
    if isinstance(action, SetWelcome):
        if len(action.text.strip()) > BODY_MAX_LEN:
            return Refusal.TEXT_TOO_LONG
        draft["entry"] = {**(draft.get("entry") or {}), "welcome": action.text.strip() or None}
        return None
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
    if isinstance(action, SetText):
        return _write(steps[action.step_id], action.text)
    if isinstance(action, AddOption):
        return _add_option(steps, action)
    way = _exit_of(steps, action.step_id, action.exit_id)
    if isinstance(way, Refusal):
        return way
    holder, key = way
    if isinstance(action, SetOptionLabel):
        return _relabel(steps[action.step_id], holder, key, action.label)
    if isinstance(action, RemoveOption):
        return _remove_option(steps[action.step_id], holder)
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
    "AddOption",
    "AddStep",
    "AiSource",
    "Connect",
    "Disconnect",
    "Draft",
    "Edited",
    "Pointing",
    "Refusal",
    "RemoveOption",
    "RemoveStep",
    "SetOptionLabel",
    "SetStart",
    "SetText",
    "SetWelcome",
    "apply_actions",
    "cuts",
    "exit_slots",
    "pointing_at",
]
