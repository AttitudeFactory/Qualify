"""Where each step, entry and line of the menu map goes (m-25434828, m-25434829).

Pure and deterministic; it never reads a text. `LR` (computer) puts one lane per actor and
one column per level of the conversation: the mockup's order (`docs/maquetas/mapa-menu-whatsapp/
react-flow-src/src/calculo.js`), without its search over every lane for the long lines, which
Python cannot afford on each change. `TB` (phone, m-25434831) is one column without lanes.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from math import ceil, isqrt, sqrt
from typing import Final, Literal

Direction = Literal["LR", "TB"]
Point = tuple[int, int]

#: The card, in px. `menu_map_canvas.jsx` draws with the same numbers (a test compares them).
STEP_W: Final = 240
CARD_H: Final = 100  # icon, name, kind and the two lines of text, always reserved
ROW_H: Final = 30  # an option, «y {n} más», the returns or the ending
PORT_IN: Final = 26  # where a line arrives, from the top of a step or entry
PORT_OUT: Final = 115  # where the line of the first option leaves

GAP: Final = 40  # between two steps of a column: «Editar» shows there
#: Kept free under every step: its notice hangs there, so that typing moves nothing.
NOTICE_H: Final = ROW_H
#: A note that wraps: this air and one line of text per `NOTE_LINE_H`; one line is a `ROW_H`.
NOTE_PAD: Final = 14
NOTE_LINE_H: Final = 16
#: Top to bottom «Editar» is a finger tall (44 px): it still fits at the least readable zoom.
STEP_GAP: Final = 60

_LANE_TOP, _LANE_BOTTOM, _LANE_GAP, _LANE_MIN = 42, 22, 14, 60
_SIDE = 28  # air at both ends of the lanes
_TRACK_START, _TRACK, _TRACK_END = 24, 11, 32  # the corridor between two columns
_EDGE = 12  # top to bottom: air at the sides
_ENTRY_GAP = 16  # one tap opens an entry, so there is no «Editar» between two
_LOOPS = 6  # bound of every «until nothing improves»
#: Pieces of line over which the crossings are no longer searched for: that search grows with
#: their square, and it runs on the event loop (5 s with 60 lists of 10 options).
_DENSE = 300


@dataclass(frozen=True)
class StepBox:
    id: str
    lane: int
    rows: int  # under the text, without the notice
    loose: bool = False
    notes_h: int = 0  # px of the notes that wrap, under the rows

    @property
    def height(self) -> int:
        return CARD_H + ROW_H * self.rows + self.notes_h


@dataclass(frozen=True)
class EntryBox:
    id: str
    height: int
    target: str | None


@dataclass(frozen=True)
class Link:
    source: str
    row: int  # the option it leaves from
    target: str


@dataclass(frozen=True)
class MapShape:
    """All the layout depends on. Two equal shapes have the same positions."""

    steps: tuple[StepBox, ...]  # in conversation order, which breaks ties
    links: tuple[Link, ...]
    entries: tuple[EntryBox, ...]
    lanes: int = 3


@dataclass
class MapLayout:
    at: dict[str, Point]  # steps and entries
    paths: dict[tuple[str, int, str], list[Point]]  # (source, row, target); entries have row 0
    lanes: list[tuple[int, int]]  # (y, height); the loose steps' lane is one more, at the end
    width: int
    height: int


@dataclass
class _Item:
    """A card, or the place where a long line crosses a column."""

    column: int
    lane: int
    height: int = 0
    card: bool = False
    entry: bool = False


@dataclass
class _Segment:
    """The part of a line between two neighbour columns."""

    source: str  # of the whole line
    target: str
    left: str
    right: str
    out: int  # from the top of `left`
    into: int  # from the top of `right`
    net: str  # lines of one net share their way


@dataclass
class _Graph:
    items: dict[str, _Item]
    gaps: list[list[_Segment]]  # by the column on their left
    chains: dict[tuple[str, int, str], list[_Segment]]
    lanes: int
    before: dict[str, list[_Segment]] = field(default_factory=lambda: defaultdict(list))
    after: dict[str, list[_Segment]] = field(default_factory=lambda: defaultdict(list))

    @property
    def dense(self) -> bool:
        return sum(map(len, self.gaps)) > _DENSE


_Order = list[list[list[str]]]  # [column][lane] → items from top to bottom


def layout(shape: MapShape, direction: Direction = "LR") -> MapLayout:
    if direction == "TB":
        return _column(shape)
    main = [s for s in shape.steps if not s.loose]
    loose = [s for s in shape.steps if s.loose]
    cap = isqrt(len(shape.steps))
    tries = []
    for n in range(3):
        graph = _graph(main, shape.links, shape.entries, shape.lanes, cap + n)
        if graph.dense and tries:  # its crossings are not counted: it would always win
            break
        tries.append(_place(graph, _sort(graph)))
        if graph.dense:
            break
    _, drawn = min(tries, key=lambda t: (t[0], t[1].width * t[1].height))
    if not loose:
        return drawn
    alone = [replace(s, lane=0) for s in loose]
    graph = _graph(alone, shape.links, (), 1, ceil(sqrt(len(loose)) / 1.5))
    _, below = _place(graph, _sort(graph))
    down = drawn.height + _LANE_GAP
    drawn.at.update({i: (x, y + down) for i, (x, y) in below.at.items()})
    drawn.paths.update({k: [(x, y + down) for x, y in p] for k, p in below.paths.items()})
    drawn.lanes += [(y + down, h) for y, h in below.lanes]
    drawn.width = max(drawn.width, below.width)
    drawn.height = down + below.height
    return drawn


def _depths(ids: Sequence[str], links: Sequence[tuple[str, str]]) -> dict[str, int]:
    """The longest way to each id; bounded, so a loop cannot hang it."""
    depth = dict.fromkeys(ids, 0)
    known = [(a, b) for a, b in links if a in depth and b in depth and a != b]
    for _ in ids:
        moved = False
        for a, b in known:
            if depth[b] <= depth[a] and depth[a] + 1 < len(depth):
                depth[b] = depth[a] + 1
                moved = True
        if not moved:
            break
    return depth


def _columns(
    steps: Sequence[StepBox], links: Sequence[Link], first: int, cap: int
) -> dict[str, int]:
    """After every step that leads to it, and at most `cap` steps per column and lane."""
    depth = _depths([s.id for s in steps], [(e.source, e.target) for e in links])
    parents: dict[str, list[str]] = defaultdict(list)
    for e in links:
        parents[e.target].append(e.source)
    column: dict[str, int] = {}
    used: dict[tuple[int, int], int] = defaultdict(int)
    for step in sorted(steps, key=lambda s: depth[s.id]):
        c = max((column[p] + 1 for p in parents[step.id] if p in column), default=first)
        while used[c, step.lane] >= cap:
            c += 1
        used[c, step.lane] += 1
        column[step.id] = c
    return column


def _graph(
    steps: Sequence[StepBox],
    links: Sequence[Link],
    entries: Sequence[EntryBox],
    lanes: int,
    cap: int,
) -> _Graph:
    column = _columns(steps, links, 1 if entries else 0, cap)
    items = {e.id: _Item(0, 0, e.height, True, True) for e in entries}
    items |= {s.id: _Item(column[s.id], s.lane, s.height + NOTICE_H, True) for s in steps}
    lines = [(e.id, 0, e.target, PORT_IN) for e in entries if e.target]
    lines += [(e.source, e.row, e.target, PORT_OUT + ROW_H * e.row) for e in links]
    # One that does not advance (a loop left in the links) gets no way of its own.
    lines = [
        line
        for line in lines
        if line[0] in items and line[2] in items and items[line[0]].column < items[line[2]].column
    ]
    shared: dict[tuple[str, int], int] = defaultdict(int)
    for source, row, _, _ in lines:
        shared[source, row] += 1
    count = max((i.column for i in items.values()), default=0) + 1
    graph = _Graph(items, [[] for _ in range(count)], {}, lanes)
    for source, row, target, out in lines:
        # «y {n} más» opens in several lines; the rest join those that reach the same step.
        fan = shared[source, row] > 1
        net = f"S {source} {row}" if fan else f"T {target}"
        way = [source]
        for c in range(items[source].column + 1, items[target].column):
            bend = f"{net} @{c}"
            items.setdefault(bend, _Item(c, items[source if fan else target].lane))
            way.append(bend)
        way.append(target)
        chain = [
            _Segment(
                source,
                target,
                left,
                right,
                out if left == source else 0,
                PORT_IN if right == target else 0,
                net,
            )
            for left, right in zip(way, way[1:])
        ]
        graph.chains[source, row, target] = chain
        for segment in chain:
            graph.gaps[items[segment.left].column].append(segment)
            graph.after[segment.left].append(segment)
            graph.before[segment.right].append(segment)
    return graph


def _sort(graph: _Graph) -> _Order:
    """The order inside each column and lane with the fewest crossings found. A dense graph
    only gets each item near the ones it is joined to."""
    dense = graph.dense
    items, columns = graph.items, len(graph.gaps)
    place: dict[str, float] = {}

    def settle(column: list[list[str]]) -> None:
        for lane, ids in enumerate(column):
            for n, i in enumerate(ids):
                place[i] = lane * 1000 + n

    def crossed(first: str, second: str) -> float:
        """The crossings between the lines of two neighbours, `first` above `second`."""
        total = 0.0
        for a in graph.before[first]:
            for b in graph.before[second]:
                if place[a.left] + a.out / 1e4 > place[b.left] + b.out / 1e4:
                    total += 0.5 if a.source == b.source else 1
        for a in graph.after[first]:
            for b in graph.after[second]:
                if place[a.right] > place[b.right]:
                    total += 1
        return total

    def crossings() -> float:
        total = 0.0
        for gap in graph.gaps:
            ends = [(place[s.left] + s.out / 1e4, place[s.right], s.source) for s in gap]
            for n, (a_left, a_right, a_source) in enumerate(ends):
                for b_left, b_right, b_source in ends[n + 1 :]:
                    if (a_left - b_left) * (a_right - b_right) < 0:
                        total += 0.5 if a_source == b_source else 1
        return total

    best: _Order = []
    fewest = float("inf")
    for backwards in (False,) if dense else (False, True):
        order: _Order = [[[] for _ in range(graph.lanes)] for _ in range(columns)]
        for i, item in items.items():
            order[item.column][item.lane].append(i)
        for column in order:
            if backwards:
                for ids in column:
                    ids.reverse()
            settle(column)
        for sweep in range(5):
            if sweep:
                right = sweep % 2 == 1
                for c in range(columns) if right else range(columns - 1, -1, -1):
                    if (c == 0) if right else (c == columns - 1):
                        continue
                    wish = {}
                    for i in (i for ids in order[c] for i in ids):
                        if right:
                            near = [place[s.left] + s.out / 1e4 for s in graph.before[i]]
                        else:
                            near = [place[s.right] for s in graph.after[i]]
                        wish[i] = sum(near) / len(near) if near else place[i]
                    for ids in order[c]:
                        ids.sort(key=wish.__getitem__)
                    settle(order[c])
                for _ in range(0 if dense else _LOOPS):
                    moved = False
                    for column in order:
                        for ids in column:
                            for n in range(len(ids) - 1):
                                a, b = ids[n], ids[n + 1]
                                if crossed(b, a) < crossed(a, b):
                                    ids[n], ids[n + 1] = b, a
                                    place[a], place[b] = place[b], place[a]
                                    moved = True
                    if not moved:
                        break
            if dense:
                best = order
                continue
            total = crossings()
            if total < fewest:
                fewest = total
                best = [[list(ids) for ids in column] for column in order]
    return best


def _between(above: _Item, below: _Item) -> int:
    if above.entry and below.entry:
        return _ENTRY_GAP
    if above.card and below.card:
        return GAP
    return 24 if above.card or below.card else 14


def _place(graph: _Graph, order: _Order) -> tuple[float, MapLayout]:
    items = graph.items

    def pitch(above: str, below: str) -> int:
        return items[above].height + _between(items[above], items[below])

    lanes: list[tuple[int, int]] = []
    y: dict[str, float] = {}
    top = 0
    for lane in range(graph.lanes):
        tall = _LANE_MIN
        for column in order:
            ids = column[lane]
            at = top + _LANE_TOP
            for n, i in enumerate(ids):
                at += pitch(ids[n - 1], i) if n else 0
                y[i] = at
            if ids:
                tall = max(tall, at + items[ids[-1]].height - top - _LANE_TOP)
        lanes.append((top, tall + _LANE_TOP + _LANE_BOTTOM))
        top += lanes[-1][1] + _LANE_GAP

    # Pull each item level with the ones it is joined to, without leaving its lane.
    for sweep in range(7):
        right = sweep % 2 == 0
        for c in range(len(order)) if right else range(len(order) - 1, -1, -1):
            for lane, ids in enumerate(order[c]):
                if not ids:
                    continue
                wish = []
                for i in ids:
                    if right:
                        near = sorted(y[s.left] + s.out - s.into for s in graph.before[i])
                    else:
                        near = sorted(y[s.right] + s.into - s.out for s in graph.after[i])
                    wish.append(near[len(near) // 2] if near else y[i])
                low = lanes[lane][0] + _LANE_TOP
                high = lanes[lane][0] + lanes[lane][1] - _LANE_BOTTOM
                for n, i in enumerate(ids):
                    wish[n] = max(wish[n], wish[n - 1] + pitch(ids[n - 1], i) if n else low)
                for n in range(len(ids) - 1, -1, -1):
                    last = n == len(ids) - 1
                    limit = (
                        high - items[ids[n]].height
                        if last
                        else wish[n + 1] - pitch(ids[n], ids[n + 1])
                    )
                    wish[n] = min(wish[n], limit)
                y.update(zip(ids, wish))

    x = [_SIDE]
    tracks: list[dict[str, int]] = []
    cost = 0.0
    for gap in graph.gaps:
        track, crossed = _corridor(gap, y, graph.dense)
        cost += crossed
        start = x[-1] + STEP_W + _TRACK_START
        tracks.append({net: start + n * _TRACK for net, n in track.items()})
        x.append(start + max(track.values(), default=0) * _TRACK + _TRACK_END)

    paths: dict[tuple[str, int, str], list[Point]] = {}
    for key, chain in graph.chains.items():
        first = chain[0]
        points = [(x[items[first.left].column] + STEP_W + 5, int(y[first.left] + first.out))]
        for s in chain:
            c = items[s.left].column
            a, b = int(y[s.left] + s.out), int(y[s.right] + s.into)
            if a != b:
                points += [(tracks[c][s.net], a), (tracks[c][s.net], b)]
        last = chain[-1]
        points.append((x[items[last.right].column] - 7, int(y[last.right] + last.into)))
        paths[key] = points
    at = {i: (x[item.column], int(y[i])) for i, item in items.items() if item.card}
    width = x[len(order) - 1] + STEP_W + _SIDE
    return cost, MapLayout(at, paths, lanes, width, top - _LANE_GAP)


def _corridor(
    gap: Sequence[_Segment], y: dict[str, float], dense: bool
) -> tuple[dict[str, int], float]:
    """A vertical track for each net between two columns, and the crossings that remain (not
    counted in a dense graph, where each net takes the first track that is free)."""
    nets: dict[str, list[tuple[float, float, _Segment]]] = defaultdict(list)
    for s in gap:
        nets[s.net].append((y[s.left] + s.out, y[s.right] + s.into, s))
    span = {
        net: (min(min(a, b) for a, b, _ in parts), max(max(a, b) for a, b, _ in parts))
        for net, parts in nets.items()
    }

    if dense:
        ends: list[float] = []  # of the last net in each track
        track = {}
        for net in sorted(nets, key=lambda k: (span[k][0], k)):
            top, bottom = span[net]
            n = next((n for n, end in enumerate(ends) if end + 20 <= top), len(ends))
            ends[n : n + 1] = [bottom]
            track[net] = n
        return track, 0.0

    def crossed(first: str, second: str) -> float:
        """With `first` on the left."""
        total = 0.0
        for a, b, p in nets[first]:
            for c, d, q in nets[second]:
                price = 0.6 if p.source == q.source or p.target == q.target else 1
                if min(c, d) < b < max(c, d):
                    total += price
                if min(a, b) < c < max(a, b):
                    total += price
                if abs(b - c) < 7 and p.target != q.target:
                    total += 40  # one on top of the other
        return total

    price = {(p, q): crossed(p, q) for p in nets for q in nets if p != q}
    row: list[str] = []

    def insert(net: str) -> int:
        """Put `net` where it crosses the least; its index."""
        total = sum(price[net, q] for q in row)
        where, least = 0, total
        for n, q in enumerate(row, 1):
            total += price[q, net] - price[net, q]
            if total < least - 1e-9:
                where, least = n, total
        row.insert(where, net)
        return where

    for net in sorted(nets, key=lambda k: (span[k][0], k)):
        insert(net)
    for _ in range(_LOOPS):
        before = list(row)
        for net in before:
            row.remove(net)
            insert(net)
        if row == before:
            break
    track = {}
    cost = 0.0
    for n, net in enumerate(row):
        free = 0
        for q in row[:n]:
            cost += price[q, net]
            if span[net][0] - 10 < span[q][1] + 10 and span[q][0] - 10 < span[net][1] + 10:
                free = max(free, track[q] + 1)
        track[net] = free
    return track, cost


def _told(steps: Sequence[StepBox], links: Sequence[Link]) -> list[str]:
    """As the conversation goes: a step after all that lead to it, the options in their order.
    Reverse postorder, so a loop only ignores the line that closes it."""
    after: dict[str, list[str]] = {s.id: [] for s in steps}
    for e in links:
        if e.source in after and e.target in after:
            after[e.source].append(e.target)
    seen: set[str] = set()
    done: list[str] = []
    for first in reversed(after):
        way = [first] if first not in seen else []
        seen.add(first)
        while way:
            ahead = next((i for i in reversed(after[way[-1]]) if i not in seen), None)
            if ahead is None:
                done.append(way.pop())
            else:
                seen.add(ahead)
                way.append(ahead)
    return done[::-1]


def _column(shape: MapShape) -> MapLayout:
    """Top to bottom, for a phone: one column in the order of the conversation (the entries
    first, the loose steps last), with every line in a gutter at its right. A single column is
    what fits 360 px with its words readable."""
    at: dict[str, Point] = {}
    top = 0
    for e in shape.entries:
        at[e.id] = (_EDGE, top)
        top += e.height + _ENTRY_GAP
    if shape.entries:
        top += STEP_GAP - _ENTRY_GAP
    height = {s.id: s.height + NOTICE_H for s in shape.steps}
    for loose in (False, True):
        for i in _told([s for s in shape.steps if s.loose == loose], shape.links):
            at[i] = (_EDGE, top)
            top += height[i] + STEP_GAP

    lines = [(e.id, 0, e.target, PORT_IN) for e in shape.entries if e.target]
    lines += [(e.source, e.row, e.target, PORT_OUT + ROW_H * e.row) for e in shape.links]
    shared: dict[tuple[str, int], int] = defaultdict(int)
    for source, row, _, _ in lines:
        shared[source, row] += 1
    ends: dict[tuple[str, int, str], tuple[tuple[object, ...], int, int]] = {}
    span: dict[tuple[object, ...], tuple[int, int]] = {}
    for source, row, target, out in lines:
        if source not in at or target not in at:
            continue
        # As from left to right: «y {n} más» opens in several, the rest join by their target.
        net = (source, row) if shared[source, row] > 1 else (target,)
        a, b = at[source][1] + out, at[target][1] + PORT_IN
        ends[source, row, target] = (net, a, b)
        low, high = span.get(net, (a, a))
        span[net] = (min(low, a, b), max(high, a, b))
    right = _EDGE + STEP_W
    track: dict[tuple[object, ...], int] = {}
    used: list[list[tuple[int, int]]] = []
    # The shortest go next to the cards, so the long ones do not cut them.
    for net in sorted(span, key=lambda k: (span[k][1] - span[k][0], span[k][0])):
        low, high = span[net]
        n = next(
            (
                n
                for n, taken in enumerate(used)
                if all(high + 20 <= a or b + 20 <= low for a, b in taken)
            ),
            len(used),
        )
        if n == len(used):
            used.append([])
        used[n].append((low, high))
        track[net] = right + _TRACK_START + n * _TRACK
    paths = {
        key: [(right + 5, a), (track[net], a), (track[net], b), (right + 7, b)]
        for key, (net, a, b) in ends.items()
    }
    width = max(track.values(), default=right) + _EDGE
    return MapLayout(at, paths, [], width, max(0, top - STEP_GAP))
