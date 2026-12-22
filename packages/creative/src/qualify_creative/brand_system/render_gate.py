"""Render control before the owner sees a proposal (ADR 52 §2.3.3): a candidate whose render
lost a price or shrank a text block below the library minimum is discarded, with the reason.

``PieceReport`` is what the render service has to say about each piece it drew. Anything missing
counts against the candidate.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from qualify_creative.brand_system.library import LIBRARY_VERSION, load_library


class PieceReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    piece: str
    price_drawn: bool
    smallest_text_scale: float = Field(
        gt=0, le=1, description="1 = no block shrunk to fit its box."
    )


def check_render(
    reports: Sequence[PieceReport],
    priced: Mapping[str, bool],
    *,
    library_version: int = LIBRARY_VERSION,
) -> list[str]:
    """Why the candidate is discarded; empty = it passes.

    ``priced``: every piece that was sent to the render -> whether its data carried a price.
    """
    minimum = load_library(library_version).min_text_scale
    by_piece: dict[str, list[PieceReport]] = {}
    for report in reports:
        by_piece.setdefault(report.piece, []).append(report)
    if not priced:
        return ["render: no piece was drawn"]
    reasons = []
    for piece, has_price in priced.items():
        if piece not in by_piece:
            reasons.append(f"render: {piece}: no report")
        for report in by_piece.get(piece, []):
            if has_price and not report.price_drawn:
                reasons.append(f"render: {piece}: the price was not drawn")
            if report.smallest_text_scale < minimum:
                reasons.append(
                    f"render: {piece}: a text block shrank to "
                    f"{report.smallest_text_scale:.2f} < {minimum}"
                )
    return reasons
