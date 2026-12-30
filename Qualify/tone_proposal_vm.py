"""What the owner reads of a tone proposal (m-25446178): each axis in words, never a 0-100
number (it says nothing to an owner, m-24848529). Pure: no state, no database."""

from __future__ import annotations

from dataclasses import dataclass

from qualify_api.creative.tone_proposal import AXES, ToneProposal

NO_SUGGESTION = (
    "Sin sugerencia: tus publicaciones no lo dejan claro. Este control queda como lo tienes."
)


@dataclass
class ToneRow:
    """One axis as the proposal shows it; without evidence `found` is False and only
    `title` and `reason` are drawn."""

    field: str = ""
    title: str = ""
    reason: str = ""
    quote: str = ""
    found: bool = False


def position(value: int, low: str, high: str) -> str:
    """Where a value sits between two poles, in words."""
    if value <= 20:
        return f"Muy {low}"
    if value <= 40:
        return f"Más {low} que {high}"
    if value < 60:
        return f"Entre {low} y {high}"
    if value < 80:
        return f"Más {high} que {low}"
    return f"Muy {high}"


def rows(proposal: ToneProposal) -> list[ToneRow]:
    """The four axes in the order of the controls."""
    found = {axis.field: axis for axis in proposal.axes}
    out: list[ToneRow] = []
    for field, low, high in AXES:
        axis = found.get(field)
        if axis is None:
            out.append(ToneRow(field, f"¿{low.capitalize()} o {high}?", NO_SUGGESTION))
        else:
            title = position(axis.value, low, high)
            out.append(ToneRow(field, title, axis.reason, f"«{axis.fragment}»", True))
    return out
