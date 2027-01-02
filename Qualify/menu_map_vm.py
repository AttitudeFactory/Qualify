"""What the menu map draws (m-25434828, m-25434829): its switches, its shape and its texts.

Exits, returns, loose steps and entries come from `menu_route`; nothing here computes a route.
The words are the editor's. Shape and texts travel apart: typing changes texts, and only a new
shape needs `map_picture` again.
"""

from __future__ import annotations

import logging
import os
import re
import textwrap
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from qualify_api.whatsapp.menus.diff import MenuDiff
from qualify_api.whatsapp.menus.starter import _texts, find_gaps, is_payment_answer

from .chat_settings_vm import STARTER_QUESTIONS_TITLE
from .menu_map_layout import (
    _LANE_BOTTOM,
    _LANE_GAP,
    _LANE_MIN,
    _LANE_TOP,
    _TRACK,
    _TRACK_END,
    _TRACK_START,
    NOTE_LINE_H,
    NOTE_PAD,
    STEP_W,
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
    ENTRY_COMMAND,
    ENTRY_FALLBACK,
    ENTRY_ICE_BREAKER,
    ENTRY_KEYWORD,
    ENTRY_START,
    EXIT_AFTER,
    FORM_SPARE,
    KEYWORDS_SHOWN,
    LOOSE_FORM,
    LOOSE_STEP,
    RETURN_TO,
    START_LABEL,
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
    NONE_VALUE,
    PAUSED_HELP,
    MenuForm,
    NodeChoiceVM,
    NodeForm,
    _node_payload,
    excerpt,
    node_labels,
)
from .whatsapp_order_form_vm import OrderFormStatus, OrderNotes

#: `off`, `view` (default, also when blank) or `edit`; anything else is `off` (m-25434833).
MENU_MAP_SWITCH: Final = "QUALIFY_MENU_MAP"
#: Which businesses see it: tenant UUIDs separated by commas, or `all`. Unset or blank: every
#: one. With any invalid entry, or only commas: none (m-25434833).
MENU_MAP_TENANTS: Final = "QUALIFY_MENU_MAP_TENANTS"

logger = logging.getLogger(__name__)
#: Invalid lists already warned about: the switch is read on every keystroke.
_warned_lists: set[str] = set()

LEADS_TO: Final = "Lleva a {step}"
MORE_OPTIONS: Final = "y {n} más"
#: On the card; the open step explains it.
LOOSE_SHORT: Final = "Nadie llega aquí"
NOTICE_ERROR: Final = "Revisar"
NOTICE_PENDING: Final = "Falta completar"
#: The way out of the map, also named by the answer of «¿Qué quieres cambiar?».
GO_PUBLISH: Final = "Listo, ir a publicar"

#: The mark of a step or way in that is not as customers see it (m-25434833), on its card.
UNPUBLISHED: Final = "Sin publicar"
#: The field of `MenuDiff.ways` of each kind of way in.
_WAY_FIELDS: Final[dict[str, str]] = {
    ENTRY_KEYWORD: "keywords",
    ENTRY_ICE_BREAKER: "ice_breakers",
    ENTRY_COMMAND: "commands",
    ENTRY_FALLBACK: "fallback_node",
}

#: The fixed line above the map: the first that holds (`live_line`).
LINE_OLDER_LIVE: Final = "Tus clientes siguen viendo la versión {n}."
LINE_NOTHING_LIVE: Final = "Tus clientes todavía no ven este menú."
LINE_SEEN: Final = "Esto es lo que ven tus clientes."
#: With the menu paused and something that is not in the version that comes back.
LINE_COMES_BACK: Final = "Si lo reanudas, vuelve la versión {n}, sin estos cambios."
#: Last, whatever the line says.
LINE_NOT_SAVED: Final = "Todavía no has guardado."
CHANGES_AT_START: Final = "Tienes cambios sin publicar al inicio del mapa."
CHANGES_LEFT: Final = "Tienes cambios sin publicar."
#: After the steps.
ALSO_AT_START: Final = "También cambiaste el inicio del mapa."
ALSO_LEFT: Final = "También hay otros cambios."
SAVE_FIX: Final = "Para guardar, completa {what}."
PUBLISH_FIX: Final = "Para publicar, completa {what}."  # once the editor saves by itself
FIX_THIS: Final = "Completar {what}"
SAVE_ENTRY: Final = "lo marcado en rojo en {where}"
#: At the left on a computer, on top on a phone.
AT_MAP_START: Final = ", al inicio del mapa"

#: The panel of each kind of way in. Each has a place on the map, also when there is none yet.
ENTRY_TITLES: Final[dict[str, str]] = {
    ENTRY_START: START_LABEL,
    ENTRY_KEYWORD: "Palabras clave",
    ENTRY_ICE_BREAKER: STARTER_QUESTIONS_TITLE,
    ENTRY_COMMAND: "Comandos",
    ENTRY_FALLBACK: "Si seguimos sin entender",
}
#: Two ways in with the same name, told apart in a list by the step each leads to.
NAMED_BY_STEP: Final = "{name} → {step}"
_ENTRY_EMPTY: Final[dict[str, str]] = {
    ENTRY_KEYWORD: "Agregar palabras clave",
    ENTRY_ICE_BREAKER: "Agregar preguntas iniciales",
    ENTRY_COMMAND: "Agregar comandos",
}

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
#: The same one while it holds a step that is already connected, which stays where it was.
UNORDERED_LANE: Final = ("Por acomodar", "Ordena el mapa")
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


def menu_map_mode(tenant_id: UUID | str | None) -> str:
    """What this business gets. Read on every call: the server decides at run time, never the
    export. Without a business, or with one the list does not name, `off`."""
    value = os.environ.get(MENU_MAP_SWITCH, "").strip().lower() or "view"
    if value not in ("view", "edit") or not business_listed(tenant_id, MENU_MAP_TENANTS):
        return "off"
    return value


def business_listed(tenant_id: UUID | str | None, variable: str) -> bool:
    """Whether the list in `variable` takes in the business; blank takes in every one. Never
    raises; an invalid list fails closed."""
    try:
        business = UUID(str(tenant_id))
    except ValueError:
        return False
    raw = os.environ.get(variable, "").strip()
    if raw.lower() in ("", "all"):
        return True
    try:
        listed = {UUID(part.strip()) for part in raw.split(",") if part.strip()}
    except ValueError:
        if f"{variable}={raw}" not in _warned_lists:
            _warned_lists.add(f"{variable}={raw}")  # never the value in the log
            logger.warning("%s has an invalid entry; it takes in no business", variable)
        return False
    return business in listed


def steps_named(names: Sequence[str], shown: int) -> list[str]:
    """The first `shown`, and how many more."""
    more = len(names) - shown
    rest = ["1 paso más" if more == 1 else f"{more} pasos más"] if more > 0 else []
    return [*names[:shown], *rest]


def entry_kinds_wrong(form: MenuForm) -> list[str]:
    """The kinds of way in with something in red, in an annotated form."""
    rows = {
        ENTRY_KEYWORD: ("keywords", form.keywords),
        ENTRY_ICE_BREAKER: ("ice_breakers", form.ice_breakers),
        ENTRY_COMMAND: ("commands", form.commands),
    }
    named = {ENTRY_FALLBACK: "fallback_node"} | {kind: key for kind, (key, _) in rows.items()}
    wrong = {kind for kind, key in named.items() if key in form.entry_errors}
    wrong |= {kind for kind, (_, ways) in rows.items() if any(way.errors for way in ways)}
    others = form.entry_errors.keys() - set(named.values())
    # "_entry" (a way in to a step that is gone) comes with the kind that has it, when it is known.
    if others - {"_entry"} or (others and not wrong):
        wrong.add(ENTRY_START)
    return [kind for kind in ENTRY_TITLES if kind in wrong]


#: On its button, which has one line.
_TO_FIX_SHOWN: Final = 24


def first_to_fix(form: MenuForm) -> tuple[str, str, str]:
    """(step id, kind of way in, what its button says) of the first thing `save_line` names in an
    annotated form that the panel can open: one of the first two, or neither."""
    ids = [n.node_id.strip() for n in form.nodes]
    for i, node in enumerate(form.nodes):
        if node.has_issue:
            if ids[i] and ids.index(ids[i]) == i:
                return ids[i], "", FIX_THIS.format(what=f"«{excerpt(node.label, _TO_FIX_SHOWN)}»")
            break  # the panel would open another one
    kind = next(iter(entry_kinds_wrong(form)), "")
    if not kind:
        return "", "", ""
    title = ENTRY_TITLES[kind]
    named = title[:1].lower() + title[1:] if kind in _ENTRY_EMPTY else f"«{title}»"
    return "", kind, FIX_THIS.format(what=named)


def save_entry(form: MenuForm, *, on_map: bool = True) -> str:
    """Where what is in red is, by its name; `on_map`: and where that is in the drawing."""
    *others, last = [f"«{ENTRY_TITLES[kind]}»" for kind in entry_kinds_wrong(form)]
    where = f"{', '.join(others)} y {last}" if others else last
    return SAVE_ENTRY.format(where=where) + (AT_MAP_START if on_map else "")


def save_line(form: MenuForm, *, on_map: bool = True, autosave: bool = False) -> str:
    """What to complete before saving an annotated form, or "". With no step or entry marked, the
    menu's own errors say it. `on_map`: there is a drawing to look at."""
    parts = steps_named([f"«{n.label}»" for n in form.nodes if n.has_issue], 1)
    if entry_kinds_wrong(form):
        parts.append(save_entry(form, on_map=on_map))
    if not parts:
        return " ".join(form.menu_errors)
    *others, last = parts
    said = PUBLISH_FIX if autosave else SAVE_FIX
    return said.format(what=f"{', '.join(others)} y {last}" if others else last)


def step_choices(
    nodes: Sequence[NodeForm], lines: Sequence[StepLines], diff: MenuDiff | None = None
) -> list[NodeChoiceVM]:
    """The steps to choose from without the drawing (`step:{id}`), with what is missing in each,
    or that customers do not see it as it is."""
    fresh = diff.added | diff.changed if diff else frozenset()
    out: dict[str, NodeChoiceVM] = {}
    for node, name, line in zip(nodes, node_labels(nodes), lines):
        step_id = node.node_id.strip()
        note = NOTICE_ERROR if node.has_issue else LOOSE_SHORT if line.is_loose else ""
        note = note or (UNPUBLISHED if step_id in fresh else "")
        if step_id:
            choice = NodeChoiceVM(f"step:{step_id}", f"{name} · {note}" if note else name)
            out.setdefault(step_id, choice)
    return list(out.values())


def entry_choices(form: MenuForm) -> list[NodeChoiceVM]:
    """The ways in to choose from without the drawing: `entry:{kind}`."""
    wrong = entry_kinds_wrong(form)
    return [
        NodeChoiceVM(f"entry:{kind}", f"{name} · {NOTICE_ERROR}" if kind in wrong else name)
        for kind, name in ENTRY_TITLES.items()
    ]


def unpublished_line(diff: MenuDiff, *, on_map: bool = True) -> str:
    """How much of the draft customers do not see, or "". The steps that were removed count, and
    are told apart: they are no longer on the map. `on_map`: there is a drawing to look at."""
    gone, total = len(diff.removed), diff.steps
    rest = bool(diff.start or diff.ways or diff.other)
    at_start = on_map and bool(diff.start or diff.ways)
    if not total:
        return (CHANGES_AT_START if at_start else CHANGES_LEFT) if rest else ""
    steps = "1 paso" if total == 1 else f"{total} pasos"
    if gone == total:
        said = (
            f"Quitaste {steps} y falta publicar {'ese cambio' if total == 1 else 'esos cambios'}."
        )
    elif gone:
        where = "mapa" if on_map else "menú"
        said = f"{steps} sin publicar: {total - gone} en el {where} y {gone} que quitaste."
    else:
        said = f"{steps} sin publicar."
    return f"{said} {ALSO_AT_START if at_start else ALSO_LEFT}" if rest else said


def live_line(
    *,
    fix: str,
    paused: bool,
    live_number: str,
    diff: MenuDiff | None,
    on_map: bool = True,
    dirty: bool = False,
) -> tuple[str, str]:
    """(text, tone): whether customers see what is on screen. `fix`: what stops saving
    (`save_line`), which already says that it is not saved; `live_number` is the version of this
    menu they get, or get again when it is resumed ("" = none); `diff`, what the draft has that it
    has not (`None` = not known); `dirty`: there is something to save."""
    if fix:
        return fix, "error"
    changes = unpublished_line(diff, on_map=on_map) if diff else ""
    if paused:
        back = LINE_COMES_BACK.format(n=live_number) if changes and live_number else ""
        said, tone = [PAUSED_HELP, changes, back], "warn"
    elif not live_number:
        said, tone = [LINE_NOTHING_LIVE], "info"
    elif diff and diff.same:
        said, tone = [LINE_SEEN], "ok"
    else:
        said, tone = [changes, LINE_OLDER_LIVE.format(n=live_number)], "info"
    if dirty:
        said.append(LINE_NOT_SAVED)
    return " ".join(filter(None, said)), tone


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
    marks: Mapping[str, str] | None = None,
    diff: MenuDiff | None = None,
) -> MapDraft:
    """The map of a draft, even a broken one. The caller has checked `menu_map_mode`.

    `route` and `lines` are `menu_route` and `step_lines` of `form`; `orders`, its
    `order_notes`; `form_status` goes on every form step. A return is not a line (it
    would be a long one) but a label; so is an exit from a loose step to one that is not. A
    repeated or empty step id counts as in `menu_route`.

    `edits` (m-25434835): the map can connect steps. Then each option has its exit `id` and
    where it leads (`target`), `more` has the ones under «y {n} más», a text always shows its
    «Después», and no row depends on where the options lead: connecting changes no height.
    `plain`: the steps whose notes go under the map and not on the card (`held_picture`).
    `marks`: the word of the steps that a change just asked for made or changed (m-25434965).
    `diff`: what customers do not see yet. A step has one mark, and that of `marks` goes first.
    """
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
        if edits and node.has_issue and _unfinished(node, steps):
            notice = {"tone": "warn", "text": NOTICE_PENDING}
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
        if marks and step_id in marks:
            texts[step_id]["mark"] = marks[step_id]
        elif diff and step_id in diff.added | diff.changed:
            texts[step_id]["unpublished"] = UNPUBLISHED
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
        same = [e for e in route.entries if e.kind == entry.kind and e.target == entry.target]
        if entry.kind == ENTRY_KEYWORD and len(same) > 1:  # each one opens its own row
            texts[key]["rows"] = [e.row for e in same[: KEYWORDS_SHOWN + 1]]
    shown = {e.id.split(":")[1] for e in entries}
    rows = (form.keywords, form.ice_breakers, form.commands)
    for (kind, title), written in zip(_ENTRY_EMPTY.items(), rows, strict=True):
        if kind not in shown:  # to add the first one, or to reach those that lead nowhere yet
            entries.append(EntryBox(key := f"entry:{kind}:", _ENTRY_H, None))
            texts[key] = {"title": ENTRY_TITLES[kind], "broken": "", "notes": []}
            if not written:
                texts[key] |= {"title": title, "empty": True}
    for key in _ways_unpublished(entries, diff) if diff else ():
        texts[key]["unpublished"] = UNPUBLISHED
    _tell_apart({e.id: e.target for e in entries}, texts)
    return MapDraft(MapShape(tuple(boxes), tuple(links), tuple(entries), len(LANES)), texts)


def _ways_unpublished(entries: Sequence[EntryBox], diff: MenuDiff) -> list[str]:
    """The ways in with something customers do not see: of several of one kind, the ones that lead
    to a step of the difference, or nowhere, as no published one does; all of them when only their
    order differs. With one removed and none left to its step there may be none to mark, and the
    fixed line says it."""
    found: list[str] = []
    for kind in ENTRY_TITLES:
        own = [e for e in entries if e.id.split(":")[1] == kind]
        if kind == ENTRY_START:
            found += [e.id for e in own if diff.start]
        elif (leads := diff.ways.get(_WAY_FIELDS[kind])) is not None:
            found += [e.id for e in own if not leads or e.target is None or e.target in leads]
    return found


def _tell_apart(leads: Mapping[str, str | None], texts: dict[str, dict[str, Any]]) -> None:
    """`choice`: the name in «Ir a…» of the ways in whose title is also another one's."""
    titles = Counter(texts[key]["title"] for key in leads)
    seen: Counter[str] = Counter()
    for key, target in leads.items():
        title = texts[key]["title"]
        if titles[title] == 1:
            continue
        step = texts[target]["title"] if target else BROKEN_TARGET
        name = NAMED_BY_STEP.format(name=title, step=step)
        seen[name] += 1
        texts[key]["choice"] = name if seen[name] == 1 else f"{name} ({seen[name]})"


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


def beside(
    picture: dict[str, Any],
    places: Mapping[str, tuple[int, int]],
    source: str,
    kind: str,
    loose: bool,
) -> dict[str, int]:
    """Where a new step goes (m-25434836): at the right of `source`, the step it was added from,
    or under it in another lane. {"x", "y" from the top of the lane, "lane", "own"}; the browser
    lowers it until it fits. `places`: the steps a person moved; `loose`: nothing leads to it."""
    own = LANE_OF[kind]
    at = next((s for s in picture["steps"] if s["id"] == source), None)
    beside_loose = at is not None and at["lane"] == len(LANES)
    lane = len(LANES) if loose or beside_loose else own
    if at is None:
        x, y = max((s["x"] for s in picture["steps"]), default=0), _LANE_TOP
    else:
        x, y = places.get(source) or (at["x"], at["y"] - picture["lanes"][at["lane"]]["y"])
    if at is None or at["lane"] == lane or not loose:
        x += STEP_W + _TRACK_START + _TRACK + _TRACK_END
    return {"x": x, "y": y if at and at["lane"] == lane else _LANE_TOP, "lane": lane, "own": own}


def held_picture(
    before: MapShape,
    picture: dict[str, Any],
    shape: MapShape,
    added: Mapping[str, dict[str, int]] | None = None,
) -> dict[str, Any] | None:
    """`shape` drawn over the places of `picture`, the automatic one of `before`: neither
    connecting (m-25434835) nor adding or removing a step (m-25434836) moves the others, also when
    it leaves one loose or changes the start. A new line has no way of its own: the browser draws
    it. `added`: the place (`beside`) of the steps made since. `None` when more than that
    changed: another kind or number of options in the steps of `before`, or an entry."""
    added = added or {}
    old = {s.id: s for s in before.steps}
    for s in shape.steps:
        had = old.get(s.id)
        if had and (had.lane, had.rows) != (s.lane, s.rows):
            return None
        if not had and (s.id not in added or added[s.id]["own"] != s.lane):
            return None

    def way(entry: str) -> str:
        return entry.split(":")[1]

    # An entry's id ends in the step it leads to: the one that changed step keeps its place.
    ids = {e.id for e in shape.entries}
    left = [e.id for e in before.entries if e.id not in ids]
    pills = {e["id"]: e for e in picture["entries"]}
    for entry in shape.entries:
        if entry.id not in pills:
            was = next((e for e in left if way(e) == way(entry.id)), None)
            if was is None:
                return None
            left.remove(was)
            pills[entry.id] = pills[was]
    # The ways in to a step that was removed become one.
    if left and old.keys() <= {s.id for s in shape.steps}:
        return None
    lanes, height = list(picture["lanes"]), picture["height"]
    if len(lanes) == len(LANES) and any(
        added[s.id]["lane"] == len(LANES) for s in shape.steps if s.id not in old
    ):
        label, hint = LOOSE_LANE
        h = _LANE_TOP + _LANE_MIN + _LANE_BOTTOM  # the browser makes it as tall as its steps
        lanes.append({"label": label, "hint": hint, "y": height + _LANE_GAP, "h": h})
        height += _LANE_GAP + h
    at = {s["id"]: s for s in picture["steps"]}
    for s in shape.steps:
        if s.id not in old:
            lane, y = added[s.id]["lane"], added[s.id]["y"]
            place = {"x": added[s.id]["x"], "y": lanes[lane]["y"] + y, "lane": lane}
            at[s.id] = {"id": s.id, **place, "added": True}
    if any(at[s.id]["lane"] == len(LANES) and not s.loose for s in shape.steps):
        label, hint = UNORDERED_LANE  # each card says whether nobody leads to it
        lanes[len(LANES)] = {**lanes[len(LANES)], "label": label, "hint": hint}
    ways = {e["id"]: e for e in picture["edges"]}

    def edge(source: str, row: int, target: str) -> dict[str, Any]:
        key = f"{source}:{row}:{target}"
        made = {"id": key, "source": source, "row": row, "target": target, "points": []}
        return ways.get(key, made)

    steps = [{**at[s.id], "h": s.height} for s in shape.steps]
    now = [s["id"] for s in steps]
    starts = [shape.entries[0].target if shape.entries else None, picture["start"]]
    return {
        **picture,
        "held": True,
        "height": height,
        "lanes": lanes,
        "start": next((i for i in [*starts, *now] if i in now), ""),
        "entries": [{**pills[e.id], "id": e.id, "h": e.height} for e in shape.entries],
        "steps": steps,
        "edges": [
            *(edge(e.id, 0, e.target) for e in shape.entries if e.target),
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


def _unfinished(node: NodeForm, steps: Collection[str]) -> bool:
    """Its error is that something is still to be written or chosen, and not what it says: a
    step just added is not a mistake."""
    has_options = node.kind in (KIND_BUTTONS, KIND_LIST)
    leads = {
        KIND_TEXT: [node.next],
        KIND_COLLECT: [node.next],
        KIND_PRODUCTS: [node.next_after_pick],
        KIND_ORDER_SUMMARY: [node.confirm_next, node.add_more_next, node.cancel_next],
    }.get(node.kind, [o.next for o in node.options] if has_options else [])
    chosen = [to.strip() for to in leads if to.strip() not in ("", NONE_VALUE)]
    if any(to not in steps for to in chosen):
        return False  # it led to a step that is gone
    waits = node.kind != KIND_TEXT and len(chosen) < len(leads)
    unnamed = has_options and not all(o.label.strip() for o in node.options)
    return waits or unnamed or not node.body.strip() or (has_options and not node.options)


def entry_row(route: MenuRoute, key: str, row: int = -1) -> int:
    """The row of its table that a way in on the map is; of several keywords, `row` when it is one
    of them and else the first. Or -1."""
    first = next((entry for pill, _, entry in _entry_pills(route) if pill == key), None)
    if first is None:
        return -1
    return row if row >= 0 and entry_key(route, first.kind, row) == key else first.row


def entry_key(route: MenuRoute, kind: str, row: int) -> str:
    """The way in on the map that has that row, or "": an empty or repeated word leads nowhere."""
    found = next((e for e in route.entries if e.kind == kind and e.row == row >= 0), None)
    for key, _, entry in _entry_pills(route) if found else ():
        if entry is found or (kind == entry.kind == ENTRY_KEYWORD and entry.target == found.target):
            return key
    return ""


def entry_rows(form: MenuForm, kind: str) -> tuple[Any, ...]:
    """What is written in the table of a kind of way in."""
    rows = {
        ENTRY_KEYWORD: [(k.word, k.node) for k in form.keywords],
        ENTRY_ICE_BREAKER: [(i.text, i.node) for i in form.ice_breakers],
        ENTRY_COMMAND: [(c.name, c.hint, c.node) for c in form.commands],
    }
    return tuple(rows.get(kind, ()))


def follow_row(before: Sequence[Any], row: int, now: Sequence[Any]) -> int:
    """Where the row `row` of `before` is after a change, or -1 when it is gone."""
    if not 0 <= row < len(before):
        return -1
    if len(now) == len(before):  # it was written in, or another one was
        return row
    same = [i for i, written in enumerate(now) if written == before[row]]
    return min(same, key=lambda i: abs(i - row), default=-1)


def _entry_pills(route: MenuRoute) -> list[tuple[str, str, RouteEntry]]:
    """(key, label, entry), one per way in; the keywords of one step share
    theirs. The key is `entry:{kind}:{step}`, with `#2`… when it repeats."""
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
