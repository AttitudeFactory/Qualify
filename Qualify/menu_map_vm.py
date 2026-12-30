"""What the menu map draws (m-25434828, m-25434829): its switch, its shape and its texts.

Exits, returns, loose steps and entries come from `menu_route`; nothing here computes a route.
The words are the list's. Shape and texts travel apart: typing changes texts, and only a new
shape needs `map_picture` again.
"""

from __future__ import annotations

import os
import re
import textwrap
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Final

from qualify_api.whatsapp.menus.starter import _texts, find_gaps, is_payment_answer

from .menu_map_layout import (
    NOTE_LINE_H,
    NOTE_PAD,
    Direction,
    EntryBox,
    Link,
    MapShape,
    StepBox,
    layout,
)
from .whatsapp_menu_edit_vm import exit_id
from .whatsapp_menu_route import (
    BROKEN_TARGET,
    END_HERE,
    ENTRY_KEYWORD,
    EXIT_AFTER,
    FORM_SPARE,
    LOOSE_FORM,
    LOOSE_STEP,
    RETURN_TO,
    START_STEP,
    MenuRoute,
    RouteEntry,
    RouteExit,
    StepLines,
    _names,
    _sources,
)
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_LABELS,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    KIND_TEXT,
    PAUSED_HELP,
    SAVE_NEEDS_FIX,
    MenuForm,
    NodeForm,
    _node_payload,
    excerpt,
    node_labels,
)
from .whatsapp_order_form_vm import OrderFormStatus, OrderNotes

#: `off` (default), `view` or `edit`; anything else is `off`.
MENU_MAP_SWITCH: Final = "QUALIFY_MENU_MAP"

LEADS_TO: Final = "Lleva a {step}"
MORE_OPTIONS: Final = "y {n} más"
#: On the card; the open step explains it with the list's words.
LOOSE_SHORT: Final = "Nadie llega aquí"
NOTICE_ERROR: Final = "Revisar"
NOTICE_PENDING: Final = "Falta completar"

#: The fixed line above the map: the first that holds (`live_line`).
LINE_OLDER_LIVE: Final = (
    "Tus clientes siguen viendo la versión {n}. Publica para que vean tus cambios."
)
LINE_NOTHING_LIVE: Final = "Tus clientes todavía no ven este menú."
LINE_SEEN: Final = "Esto es lo que ven tus clientes."

OPTIONS_SHOWN: Final = 3
TEXT_SHOWN: Final = 90  # what fits in the two lines of the card
#: A note of the card: letters that surely fit in one of its lines, and lines before it is cut.
_NOTE_CHARS, NOTE_LINES = 28, 8

#: Lanes by who acts, top to bottom; the loose steps go below them.
LANES: Final = (
    ("Tu cliente", "Escribe o llena datos"),
    ("Qualify", "Responde solo"),
    ("Tu equipo", "Atiende el chat"),
)
LOOSE_LANE: Final = ("Pasos sueltos", LOOSE_SHORT)
LANE_OF: Final[dict[str, int]] = {
    KIND_COLLECT: 0,
    KIND_FLOW: 0,
    KIND_TEXT: 1,
    KIND_BUTTONS: 1,
    KIND_LIST: 1,
    KIND_PRODUCTS: 1,
    KIND_ORDER_SUMMARY: 1,
    KIND_HANDOFF: 2,
}

_ENTRY_H, _ENTRY_TALL_H = 52, 68


def menu_map_mode() -> str:
    """Read on every call: the server decides at run time, never the export."""
    value = os.environ.get(MENU_MAP_SWITCH, "").strip().lower()
    return value if value in ("view", "edit") else "off"


def live_line(*, errors: bool, paused: bool, live_number: str, seen: bool) -> tuple[str, str]:
    """(text, tone): whether customers see what is on screen. `live_number` is the version of
    this menu they get ("" = none); `seen`, that it is the one on screen, unchanged."""
    if errors:
        return SAVE_NEEDS_FIX, "error"
    if paused:
        return PAUSED_HELP, "warn"
    if not live_number:
        return LINE_NOTHING_LIVE, "info"
    if not seen:
        return LINE_OLDER_LIVE.format(n=live_number), "info"
    return LINE_SEEN, "ok"


@dataclass(frozen=True)
class MapDraft:
    """`shape` decides every position; `texts` is what each step and entry says, by id."""

    shape: MapShape
    texts: dict[str, dict[str, Any]]


def map_draft(
    form: MenuForm,
    route: MenuRoute,
    lines: Sequence[StepLines],
    *,
    payments_offered: bool = False,
    orders: Sequence[OrderNotes] = (),
    form_status: OrderFormStatus | None = None,
    edits: bool = False,
    plain: Collection[str] = (),
) -> MapDraft | None:
    """The map of a draft, even a broken one; `None` with the switch off.

    `route` and `lines` are `menu_route` and `step_lines` of `form`; `orders`, its
    `order_notes`; `form_status` goes on every form step. A return is not a line (it
    would be a long one) but a label; so is an exit from a loose step to one that is not. A
    repeated or empty step id counts as in `menu_route`.

    `edits` (m-25434835): the map can connect steps. Then each option has its exit `id` and
    where it leads (`target`), `more` has the ones under «y {n} más», a text always shows its
    «Después», and no row depends on where the options lead: connecting changes no height.
    `plain`: the steps whose notes go under the map and not on the card (`held_picture`).
    """
    if menu_map_mode() == "off":
        return None
    steps: dict[str, tuple[NodeForm, str, StepLines]] = {}
    for node, name, line in zip(form.nodes, node_labels(form.nodes), lines, strict=True):
        if node.node_id.strip():
            steps.setdefault(node.node_id.strip(), (node, name, line))
    ordering: dict[str, OrderNotes] = {}
    for node, order in zip(form.nodes, orders):
        ordering.setdefault(node.node_id.strip(), order)
    # Quoted one by one: on a card «Ver menú y pedir» reads as part of the sentence.
    names = {step_id: f"«{name}»" for step_id, (_, name, _) in steps.items()}
    first = form.start_node.strip()

    boxes: list[StepBox] = []
    links: dict[Link, None] = {}
    texts: dict[str, dict[str, Any]] = {}
    for step_id in _conversation_order(route):
        node, name, line = steps[step_id]
        step = route.steps[step_id]
        exits = step.exits
        back = _targets([e for e in exits if e.is_return], names)
        # A text's only exit that goes back is said once, by the row of the returns.
        rows = [] if node.kind == KIND_TEXT and back and not edits else exits
        ending = step.ending
        if edits and ending == END_HERE:  # said by its «Después»
            rows, ending = (RouteExit("next", EXIT_AFTER, "", None, False),), ""
        shown, hidden = rows[:OPTIONS_SHOWN], rows[OPTIONS_SHOWN:]

        def drawn(exit_: RouteExit, loose: bool = line.is_loose) -> bool:
            if exit_.target is None or exit_.is_return:
                return False
            return steps[exit_.target][2].is_loose == loose

        for row, exit_ in enumerate(rows):
            if drawn(exit_):
                links[Link(step_id, min(row, OPTIONS_SHOWN), exit_.target)] = None
        known = Counter(e.key for e in rows)

        def option(exit_: RouteExit, step_kind: str = node.kind) -> dict[str, Any]:
            ends = exit_.target is None and not exit_.broken
            told = {
                "label": exit_.label,
                "to": END_HERE if ends else _destination([exit_], names),
                "line": drawn(exit_),
            }
            if edits:  # an id that two options share names none of them
                key = exit_id(step_kind, exit_.key) if known[exit_.key] == 1 else ""
                told |= {"id": key, "target": exit_.target or ""}
            return told

        options = [option(e) for e in shown]
        if hidden:
            options.append(
                {
                    "label": MORE_OPTIONS.format(n=len(hidden)),
                    "to": _destination(hidden, names),
                    "line": any(drawn(e) for e in hidden),
                }
            )
        notice = _notice(step_id, node, payments_offered)
        order = ordering.get(step_id, OrderNotes())
        status = form_status if node.kind == KIND_FLOW else None
        said = [_card_note(t) for t in (order.exit_note, order.person_note) if t]
        off_card = [note["text"] for note in said] if step_id in plain else []
        if off_card:
            said = []
        if status:  # one warning at a time: the step's own goes first
            said.insert(0, _card_note(status.text, warns=status.warns and not notice))
        texts[step_id] = {
            "title": name,
            "kind": node.kind,
            "kindLabel": KIND_LABELS[node.kind],
            "start": START_STEP if step_id == first else "",
            "text": excerpt(" ".join(node.body.replace("{total}", "…").split()), TEXT_SHOWN),
            "options": options,
            "leads": _leads([steps[e.target][1] for e in exits if e.target and not e.is_return]),
            "returns": _names(RETURN_TO.format(step="{names}"), back),
            "ending": ending,
            "loose": LOOSE_SHORT if line.is_loose else "",
            "said": said,
            "notice": notice,
            "notes": [
                *off_card,
                *(s["text"] for s in said if s["cut"]),
                *_loose_note(line, form_status),
                *line.notes,
                *([order.intro] if order.intro else []),
                *([order.payment] if order.payment else []),
            ],
        }
        if edits:
            texts[step_id]["more"] = [option(e) for e in hidden]
        count = len(options) + (bool(back) and not edits) + bool(ending)
        notes_h = sum(s["h"] for s in said)
        boxes.append(StepBox(step_id, LANE_OF[node.kind], count, line.is_loose, notes_h))

    entries: list[EntryBox] = []
    for key, label, entry in _entry_pills(route):
        tall = entry.target is None  # broken, or the long sentence of an unset fallback
        entries.append(EntryBox(key, _ENTRY_TALL_H if tall else _ENTRY_H, entry.target))
        texts[key] = {
            "title": label[:1].upper() + label[1:],
            "broken": BROKEN_TARGET if entry.broken else "",
            "notes": list(entry.notes),
        }
    return MapDraft(MapShape(tuple(boxes), tuple(links), tuple(entries), len(LANES)), texts)


def map_picture(shape: MapShape, direction: Direction = "LR") -> dict[str, Any]:
    """The positions of `shape`, for the browser. Needed again only when the shape changes."""
    drawn = layout(shape, direction)

    def edge(source: str, row: int, target: str) -> dict[str, Any]:
        return {
            "id": f"{source}:{row}:{target}",
            "source": source,
            "row": row,
            "target": target,
            "points": drawn.paths.get((source, row, target), []),
        }

    start = shape.entries[0].target if shape.entries else None
    steps = shape.steps  # in conversation order: the one of the keyboard and the screen reader
    if direction == "TB":
        steps = tuple(sorted(steps, key=lambda s: drawn.at[s.id][1]))
    names = [*LANES[: shape.lanes], LOOSE_LANE]
    return {
        "direction": direction,
        "width": drawn.width,
        "height": drawn.height,
        "start": start or (shape.steps[0].id if shape.steps else ""),
        "lanes": [
            {"label": label, "hint": hint, "y": y, "h": h}
            for (label, hint), (y, h) in zip(names, drawn.lanes)
        ],
        "entries": [
            {"id": e.id, "x": drawn.at[e.id][0], "y": drawn.at[e.id][1], "h": e.height}
            for e in shape.entries
        ],
        "steps": [
            {
                "id": s.id,
                "x": drawn.at[s.id][0],
                "y": drawn.at[s.id][1],
                "h": s.height,
                "lane": len(LANES) if s.loose else s.lane,
            }
            for s in steps
        ],
        "edges": [
            *(edge(e.id, 0, e.target) for e in shape.entries if e.target),
            *(edge(link.source, link.row, link.target) for link in shape.links),
        ],
    }


def taller_steps(before: MapShape, now: MapShape) -> frozenset[str]:
    """The steps whose notes no longer fit in the height they had."""
    had = {s.id: s.notes_h for s in before.steps}
    return frozenset(s.id for s in now.steps if s.notes_h > had.get(s.id, s.notes_h))


def held_picture(
    before: MapShape, picture: dict[str, Any], shape: MapShape
) -> dict[str, Any] | None:
    """`shape` drawn over the places of `picture`, the automatic one of `before`: connecting
    moves no step (m-25434835), also when it leaves one loose or changes the start. A new line has
    no way of its own: the browser draws it. `None` when more than the connections changed: a
    step more or less, another kind or number of options, or an entry."""

    def fixed(of: MapShape) -> dict[str, tuple[int, int]]:
        return {s.id: (s.lane, s.rows) for s in of.steps}

    old, new = before.entries, shape.entries
    # An entry's id ends in the step it leads to: the one that changed step keeps its place.
    left = [e.id for e in old if e.id not in {n.id for n in new}]
    came = [e.id for e in new if e.id not in {o.id for o in old}]

    def way(entry: str) -> str:
        return entry.split(":")[1]

    if fixed(before) != fixed(shape) or [way(e) for e in left] != [way(e) for e in came]:
        return None
    at = {s["id"]: s for s in picture["steps"]}
    pills = {e["id"]: e for e in picture["entries"]}
    pills |= {new_id: pills[old_id] for old_id, new_id in zip(left, came)}
    ways = {e["id"]: e for e in picture["edges"]}

    def edge(source: str, row: int, target: str) -> dict[str, Any]:
        key = f"{source}:{row}:{target}"
        made = {"id": key, "source": source, "row": row, "target": target, "points": []}
        return ways.get(key, made)

    return {
        **picture,
        "held": True,
        "start": (new[0].target if new else None) or picture["start"],
        "entries": [{**pills[e.id], "id": e.id, "h": e.height} for e in new],
        "steps": [{**at[s.id], "h": s.height} for s in shape.steps],
        "edges": [
            *(edge(e.id, 0, e.target) for e in new if e.target),
            *(edge(link.source, link.row, link.target) for link in shape.links),
        ],
    }


def changed_texts(
    sent: dict[str, dict[str, Any]], now: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """What the browser needs over the `texts` it already has: `MenuMap(patch=…)`."""
    return {key: text for key, text in now.items() if sent.get(key) != text}


def _conversation_order(route: MenuRoute) -> list[str]:
    """Depth first from the entries, options in their order; then the steps left."""
    order: dict[str, None] = {}
    pending = [*(e.target for e in route.entries if e.target), *route.steps][::-1]
    while pending:
        step_id = pending.pop()
        if step_id not in order:
            order[step_id] = None
            pending += [e.target for e in reversed(route.steps[step_id].exits) if e.target]
    return list(order)


def _targets(exits: Sequence[RouteExit], names: dict[str, str]) -> list[str]:
    return [names[t] for t in dict.fromkeys(e.target for e in exits if e.target)]


def _card_note(text: str, *, warns: bool = False) -> dict[str, Any]:
    """A note inside the card, with the height it is given: `h` never depends on `warns`."""
    lines = len(textwrap.wrap(text, _NOTE_CHARS))
    return {
        "text": text,
        "tone": "warn" if warns else "",
        "h": NOTE_PAD + NOTE_LINE_H * min(lines, NOTE_LINES),
        "cut": lines > NOTE_LINES,  # then the whole text is also under the map
    }


def _leads(names: Sequence[str]) -> str:
    """«Lleva a Ver productos, Horario y Pagos»: where a step leads, to be heard."""
    *others, last = dict.fromkeys(names) or [""]
    if not others:
        return LEADS_TO.format(step=last) if last else ""
    y = "e" if re.match(r"h?[ií](?!e)", last.lower()) else "y"
    return LEADS_TO.format(step=f"{', '.join(others)} {y} {last}")


def _loose_note(line: StepLines, form: OrderFormStatus | None) -> list[str]:
    """Why nobody gets to this step, as its editor explains it."""
    if not line.is_loose:
        return []
    if line.is_loose_form:
        return [] if form and form.says_loose else [LOOSE_FORM]
    if line.is_spare_form:
        return [FORM_SPARE]
    return [line.unused_note or LOOSE_STEP]


def _destination(exits: Sequence[RouteExit], names: dict[str, str]) -> str:
    """Where these exits lead, in words; a missing destination goes first."""
    if any(e.broken for e in exits):
        return BROKEN_TARGET
    template = RETURN_TO if all(e.is_return for e in exits) else LEADS_TO
    return _names(template.format(step="{names}"), _targets(exits, names))


def _notice(step_id: str, node: NodeForm, payments_offered: bool) -> dict[str, str] | None:
    """One notice per step: an error, else a «[…]» still to complete."""
    if node.has_issue:
        return {"tone": "error", "text": NOTICE_ERROR}
    if payments_offered and is_payment_answer(step_id, node):
        return None  # composed live, as `definition_gaps`
    payload = {k: v for k, v in _node_payload(node)[0].items() if k != "title"}
    if any(find_gaps(text) for text in _texts(payload)):
        return {"tone": "warn", "text": NOTICE_PENDING}
    return None


def _entry_pills(route: MenuRoute) -> list[tuple[str, str, RouteEntry]]:
    """(key, label, entry), one per way in; the keywords of one step share theirs, as in the
    list. The key is `entry:{kind}:{step}`, with `#2`… when it repeats."""
    pills: dict[str, tuple[str, str, RouteEntry]] = {}
    for target in dict.fromkeys(e.target for e in route.entries):
        same = [e for e in route.entries if e.target == target]
        first_word = next((e for e in same if e.kind == ENTRY_KEYWORD), None)
        ways = [e for e in same if e.kind != ENTRY_KEYWORD or e is first_word]
        for entry, label in zip(ways, _sources(same, full=False), strict=True):
            key = base = f"entry:{entry.kind}:{target or ''}"
            n = 1
            while key in pills:
                n += 1
                key = f"{base}#{n}"
            pills[key] = (key, label, entry)
    return list(pills.values())
