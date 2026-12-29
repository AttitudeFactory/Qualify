"""m-25434821 — «Deshacer» of the menu editor: pure functions over packed snapshots.

A snapshot is the form's editable fields as compressed JSON, one piece for the menu and
one per step, so snapshots share the steps a change left alone. What `validate_form`
computes (errors, notices, labels shown) is left out and computed again on restore."""

from __future__ import annotations

import json
import zlib
from dataclasses import fields
from typing import Any, Final

from .whatsapp_menu_vm import (
    CommandForm,
    IceBreakerForm,
    KeywordForm,
    MenuForm,
    NodeForm,
    OptionForm,
)

UNDO_LIMIT: Final = 20

#: The fields `validate_form` computes, per form class. Every other field is stored.
COMPUTED: Final[dict[type, frozenset[str]]] = {
    MenuForm: frozenset({"entry_errors", "menu_errors"}),
    NodeForm: frozenset({"errors", "has_issue", "kind_label", "label"}),
    OptionForm: frozenset({"errors"}),
    KeywordForm: frozenset({"errors"}),
    IceBreakerForm: frozenset({"errors"}),
    CommandForm: frozenset({"errors"}),
}

#: The class of the rows each list field holds.
_ROWS: Final[dict[str, type]] = {
    "keywords": KeywordForm,
    "ice_breakers": IceBreakerForm,
    "commands": CommandForm,
    "nodes": NodeForm,
    "options": OptionForm,
}

#: A packed form: the menu without its steps, then each step.
Snapshot = tuple[bytes, ...]
#: One change: its number (never reused, so a toast can name it) and the form before it.
Change = tuple[int, Snapshot]


def _plain(row: Any) -> dict[str, Any]:
    skip = COMPUTED[row.__class__]  # not `type`: a state's rows come wrapped in proxies
    out: dict[str, Any] = {}
    for f in fields(row):
        if f.name not in skip:
            value = getattr(row, f.name)
            out[f.name] = [_plain(v) for v in value] if f.name in _ROWS else value
    return out


def _zip(data: dict[str, Any]) -> bytes:
    return zlib.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), 1)


def _unzip(blob: bytes) -> dict[str, Any]:
    return json.loads(zlib.decompress(blob))


def pack(form: MenuForm, previous: Snapshot = ()) -> Snapshot:
    """`form` packed; a piece equal to one of `previous` is that same object, so the
    session stores it once."""
    data = _plain(form)
    nodes = data.pop("nodes")
    seen = {piece: piece for piece in previous}
    return tuple(seen.get(piece, piece) for piece in map(_zip, [data, *nodes]))


def _build(cls: type, data: dict[str, Any]) -> Any:
    return cls(
        **{k: [_build(_ROWS[k], v) for v in val] if k in _ROWS else val for k, val in data.items()}
    )


def unpack(snapshot: Snapshot) -> MenuForm:
    head, *nodes = map(_unzip, snapshot)
    return _build(MenuForm, {**head, "nodes": nodes})


def _leaves(value: Any, path: str, out: dict[str, Any]) -> dict[str, Any]:
    if isinstance(value, dict | list) and value:
        items = value.items() if isinstance(value, dict) else enumerate(value)
        for key, item in items:
            _leaves(item, f"{path}/{key}", out)
    else:
        out[path] = value
    return out


def change_key(before: Snapshot, after: Snapshot) -> str:
    """The one field that differs between two snapshots of the same shape ("" when the
    change is anything else): what makes consecutive typing one change."""
    if len(before) != len(after):
        return ""
    pieces = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    if len(pieces) != 1:
        return ""
    a = _leaves(_unzip(before[pieces[0]]), "", {})
    b = _leaves(_unzip(after[pieces[0]]), "", {})
    if a.keys() != b.keys():
        return ""
    changed = [path for path in a if a[path] != b[path]]
    return f"{pieces[0]}{changed[0]}" if len(changed) == 1 else ""


def record(
    stack: list[Change],
    key: str,
    last: Snapshot,
    new: Snapshot,
    serial: int,
    group: str = "",
) -> tuple[list[Change], str]:
    """The history after the form went from `last` to `new`, and the key of its newest
    change. `group` overrides the key (a lifted answer's moves are one change). A run of
    one key that ends where it began leaves no change."""
    if not last or new == last:
        return stack, key
    change = group or change_key(last, new)
    if change and change == key and stack:
        return (stack[:-1], "") if stack[-1][1] == new else (stack, key)
    return [*stack, (serial, last)][-UNDO_LIMIT:], change
