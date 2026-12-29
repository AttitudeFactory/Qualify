"""Where each step of the menu map goes (m-25434828). Pure and deterministic.

One rank per level of the conversation: left to right (`LR`, computer) or top to bottom (`TB`,
phone). Every step has the same size, so no two can overlap.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Final, Literal

Direction = Literal["LR", "TB"]


@dataclass(frozen=True)
class StepSize:
    """The design system sets these; the defaults only fit the placeholder step."""

    width: int = 220
    height: int = 72
    rank_gap: int = 80  # between a step and the ones it leads to
    sibling_gap: int = 24


DEFAULT_SIZE: Final = StepSize()


def layout(
    ids: Sequence[str],
    links: Sequence[tuple[str, str]],
    loose: Collection[str] = (),
    direction: Direction = "LR",
    size: StepSize = DEFAULT_SIZE,
) -> dict[str, tuple[int, int]]:
    """(x, y) of each step. `ids` come in conversation order, which breaks ties; `links` are
    the arrows that go forward (no returns). `loose` steps go apart, after the last rank."""
    along, across = (size.width, size.height) if direction == "LR" else (size.height, size.width)
    pitch = across + size.sibling_gap
    out: dict[str, tuple[int, int]] = {}
    first_rank = 0
    for group in ([i for i in ids if i not in loose], [i for i in ids if i in loose]):
        if not group:
            continue
        parents: dict[str, list[str]] = {i: [] for i in group}
        for source, target in links:
            if source in parents and target in parents and source != target:
                parents[target].append(source)
        rank = dict.fromkeys(group, 0)
        for _ in group:  # longest path; bounded, so a loop cannot hang it
            for i in group:
                rank[i] = max((rank[p] + 1 for p in parents[i]), default=0)
        cross: dict[str, int] = {}
        for level in sorted(set(rank.values())):
            column = [i for i in group if rank[i] == level]
            wish = {}  # level with the steps that lead here
            for i in column:
                placed = [cross[p] for p in parents[i] if p in cross]
                wish[i] = sum(placed) / len(placed) if placed else 0.0
            column.sort(key=wish.__getitem__)
            middle = sum(wish.values()) / len(column)
            start = round(middle - (len(column) - 1) * pitch / 2)
            for n, i in enumerate(column):
                cross[i] = start + n * pitch
                main = (first_rank + level) * (along + size.rank_gap)
                out[i] = (main, cross[i]) if direction == "LR" else (cross[i], main)
        first_rank += max(rank.values()) + 2  # one empty rank before the loose steps
    return out
