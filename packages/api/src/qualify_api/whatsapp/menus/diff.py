"""What a menu draft has that another version of the menu has not (m-25434833). Pure: no database,
no screen.

Both sides are definition JSON and neither has to be valid: a menu being edited has half-written
steps. Steps are compared by id, which never changes (`ids.py`), and as the schema reads them, so
the order of the keys, a default left out, or an empty text instead of none are no difference.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from pydantic import TypeAdapter, ValidationError

from .edit import Draft
from .schema import EntryConfig, Node

_STEP: Final[TypeAdapter[Node]] = TypeAdapter(Node)
#: The fields of `EntryConfig` that are ways in to a step, each with its own rows or step.
WAYS_IN: Final = ("keywords", "ice_breakers", "commands", "fallback_node")


@dataclass(frozen=True)
class MenuDiff:
    """`added` and `changed` are ids of `now`, `removed` of `before`."""

    added: frozenset[str] = frozenset()
    changed: frozenset[str] = frozenset()
    removed: frozenset[str] = frozenset()
    #: How the conversation starts: the greeting, whether it answers the first message, the step.
    start: bool = False
    #: Field of `WAYS_IN` → the steps that what differs leads to, on either side. Empty when only
    #: the order differs.
    ways: Mapping[str, frozenset[str]] = field(default_factory=dict)
    #: Something that is neither a step nor a way in.
    other: bool = False

    @property
    def steps(self) -> int:
        return len(self.added) + len(self.changed) + len(self.removed)

    @property
    def same(self) -> bool:
        return not (self.steps or self.start or self.ways or self.other)


def menu_diff(before: Draft, now: Draft) -> MenuDiff:
    """What `now` adds, changes and removes."""
    had, has = before.get("nodes") or {}, now.get("nodes") or {}
    was, entry = before.get("entry") or {}, now.get("entry") or {}
    ways: dict[str, frozenset[str]] = {}
    start = before.get("start_node") != now.get("start_node")
    other = False
    if was != entry:
        was, entry = _read_entry(was), _read_entry(entry)
        for key in was.keys() | entry.keys():
            one, two = was.get(key), entry.get(key)
            if _filled([one]) == _filled([two]):
                continue
            if key in WAYS_IN:
                ways[key] = _leads(key, one, two)
            elif key in ("welcome", "on_first_message"):
                start = True
            else:
                other = True
    known = {"nodes", "entry", "start_node"}
    return MenuDiff(
        added=frozenset(has.keys() - had.keys()),
        changed=frozenset(i for i in has.keys() & had.keys() if not _same_step(had[i], has[i])),
        removed=frozenset(had.keys() - has.keys()),
        start=start,
        ways=ways,
        other=other or _rest(before, known) != _rest(now, known),
    )


def _rest(draft: Draft, known: Iterable[str]) -> Draft:
    return {"version": 1} | {k: v for k, v in draft.items() if k not in known}


def _same_step(one: Any, two: Any) -> bool:
    # Most steps are the same as written: only the others are read with the schema.
    return one == two or _read_step(one) == _read_step(two)


def _read_step(raw: Any) -> Any:
    try:
        return _filled(_STEP.validate_python(raw).model_dump(mode="json"))
    except ValidationError:
        return _filled(raw)  # half written: it differs from any valid one


def _filled(value: Any) -> Any:
    """Without what is empty: an empty text says the same as none."""
    if isinstance(value, Mapping):
        return {k: _filled(v) for k, v in value.items() if v not in (None, "")}
    return [_filled(v) for v in value] if isinstance(value, list) else value or None


def _read_entry(raw: Draft) -> Draft:
    """Field by field, so that one half written does not make the others differ."""
    out: Draft = {}
    for key in raw.keys() | EntryConfig.model_fields.keys():
        given = {key: raw[key]} if key in raw else {}
        try:
            out[key] = EntryConfig.model_validate(given).model_dump(mode="json")[key]
        except (ValidationError, KeyError):
            out[key] = raw[key]
    return out


def _leads(key: str, one: Any, two: Any) -> frozenset[str]:
    """Where the rows that only one side has lead."""
    only = _rows(key, one) ^ _rows(key, two)
    return frozenset(str(step or "") for _, step in only)


def _rows(key: str, value: Any) -> set[tuple[Any, Any]]:
    if key == "fallback_node":
        return {("", value)}
    if key == "keywords":
        return set((value or {}).items())
    return {((r.get("text"), r.get("name"), r.get("hint")), r.get("node")) for r in value or []}
